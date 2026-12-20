# -*- coding: utf-8 -*-
"""Traductor: bloque de condacts de Scriba (texto) -> bytecode del motor nativo."""
import re, paws_lang as pl, game_engine as ge
COP=ge.COP

class Ctx:
    def __init__(self, msgbase=0):
        self.msgbase=msgbase; self.messages=[]; self.msgmap={}
        self.vars={}; self.locs={}; self.objs={}
        self.verbs={}; self.nouns={}; self.timers={}
        self.strict=False; self.warnings=[]; self.fxlist=[]
        self.subs={}                     # NOMBRE de subrutina -> numero
    def msg(self,t):
        if t in self.msgmap: return self.msgmap[t]
        i=self.msgbase+len(self.messages); self.messages.append(t); self.msgmap[t]=i; return i
    def var(self,n):
        k=n.upper().replace('_','')
        if k in self.vars: return self.vars[k]
        self.vars[k]=len(self.vars); return self.vars[k]
    def loc(self,n):
        if n in self.locs: return self.locs[n]
        if self.strict: raise KeyError('loc '+n)
        self.locs[n]=len(self.locs); return self.locs[n]
    def obj(self,n):
        if str(n).upper()=='#DOALL': return DOALL_OBJ
        for k in (n, n.upper(), n.lower()):
            if k in self.objs: return self.objs[k]
        if self.strict: raise KeyError('obj '+n)
        self.objs[n.upper()]=len(self.objs); return self.objs[n.upper()]

CMP={'=':'EQ','==':'EQ','<>':'NE','!=':'NE','<':'LT','>':'GT'}
# En los operandos de objeto, 255 es #DOALL: el objeto de la vuelta en curso
# (el motor lo cambia por curobj en getob). Los objetos son 0-254.
DOALL_OBJ=255

def _palabra_id(ctx, w, tablas):
    """Id de una palabra del autor (ON, VERB, NOUN1...) como la ve el
    jugador: '#objeto' vale por su nombre, y una palabra larga por sus 5
    primeras letras, que es lo que guarda el vocabulario. None si no esta."""
    u=str(w).upper()
    if u.startswith('#'): u=getattr(ctx,'objnoun',{}).get(u,u)
    u=_sx.translit(u).upper()
    for k in (u,u[:5]):
        for t in tablas:
            if k in t: return t[k]
    return None

def _es_prop(a):
    """('var', '#objeto.propiedad') -> True. paws_lang deja las propiedades de
    objeto como si fueran el nombre de una variable."""
    return a[0]=='var' and str(a[1]).startswith('#') and '.' in str(a[1])

def _prop_rpn(name,ctx):
    """#objeto.propiedad como valor en una expresion. Hasta la 3.0 caia en
    ctx.var() y era una variable nueva que valia siempre 0: IF #pilas.carried
    no se cumplia nunca en las maquinas nativas (en PC si). Las que cambian en
    la partida van al motor; las demas no pueden cambiar en nativo (no hay
    LET para ellas) y valen lo que diga el YAML, como en el interprete."""
    base,_s,p=str(name).partition('.')
    p=p.lower(); o=ctx.obj(base)
    din={'carried':'CARRIED','worn':'WORN','present':'PRESENT','open':'HASOBJOPEN',
         'lit':'OBJLIT','locked':'OBJLOCK'}
    if p in din: return [(din[p],o)]
    if o==DOALL_OBJ:
        raise ValueError('%s: en las maquinas, de #DOALL solo se leen carried, worn, '
                         'present, open, lit, locked e isat' % name)
    O=getattr(ctx,'objdata',{}).get(base.upper(),{})
    if p in ('fixed',):
        v='fixed' in [str(x).lower() for x in (O.get('attributes') or [])] or bool(O.get('fixed'))
    elif p in ('light_source','light'):
        v=bool(O.get('light_source') or O.get('light'))
    elif p in ('openable','wearable','container'):
        v=bool(O.get(p))
    elif p=='weight':
        v=int(O.get('weight') or 0)
    elif p in ('isat','loc','location'):
        raise ValueError('%s solo se puede comparar con un destino: %s = @sala, @INVEN, '
                         '@ONME, @NOWHERE o #contenedor' % (name,name))
    else:
        raise ValueError('propiedad de objeto desconocida: %s' % name)
    return [('CONST',int(v)&0xFF)]

def expr_rpn(a,ctx):
    t=a[0]
    if t=='num': return [('CONST',a[1])]
    if _es_prop(a): return _prop_rpn(a[1],ctx)
    # #objeto suelto: su numero, para compararlo con #DOALL (IF #DOALL = #llave)
    if t=='var' and str(a[1]).startswith('#'):
        o=ctx.obj(a[1])
        return [('DOBJ',)] if o==DOALL_OBJ else [('CONST',o)]
    if t=='var': return [('VAR',ctx.var(a[1]))]
    if t=='bin':
        # * / y MOD llegaron en la 3.0: antes daban un KeyError al exportar
        op={'+':'ADD','-':'SUB','*':'MUL','/':'DIV','MOD':'MOD'}[a[1]]
        return expr_rpn(a[2],ctx)+expr_rpn(a[3],ctx)+[(op,)]
    if t=='neg':                       # -x es 0 - x (en un byte, da la vuelta)
        return [('CONST',0)]+expr_rpn(a[1],ctx)+[('SUB',)]
    raise ValueError('expr no soportada: %r'%(a,))

PREDMAP={'AT':'AT','NOTAT':'NOTAT','ZERO':'ZERO','NOTZERO':'NOTZERO','DARK':'DARK',
 'CARRIED':'CARRIED','NOTCARR':'NOTCARR','PRESENT':'PRESENT','ABSENT':'ABSENT',
 'ISAT':'ISAT','CHANCE':'CHANCE','WORN':'WORN','NOTWORN':'NOTWORN',
 'VERB':'VERB','NOUN1':'NOUN1','NOUN2':'NOUN2','TIMER':'TIMER','HASOBJOPEN':'HASOBJOPEN'}

def _destval(ctx,dst):
    # destino para ISAT: localizacion o sentinel (INVEN/PUESTO/NADA)
    u=str(dst).upper()
    if u in ('INVEN','@INVEN'): return ge.CARRIED
    if u in ('PUESTO','WORN','@ONME'): return ge.WORN
    if u in ('NADA','NOWHERE','@NOWHERE'): return ge.NOWHERE
    return ctx.loc(dst)

def _isat_rpn(ctx,o,dst):
    # ISAT admite tres clases de destino: sentinel, localizacion (@id) y
    # contenedor (#id).  El tercero no cabe en un byte de OBJLOC, porque un
    # objeto dentro de un contenedor guarda OBJLOC=CONTAINED y el contenedor
    # en OBJIN; por eso lleva su propio opcode (ISIN).
    s=str(dst); u=s.upper()
    if u in ('AQUI','@AQUI'):          return [('OBJHERE',o)]   # la sala del jugador
    if u=='#DOALL':
        raise ValueError('#DOALL no puede ser el destino (el contenedor) en las maquinas')
    if u in ('INVEN','@INVEN'):        return [('ISAT',o,ge.CARRIED)]
    if u in ('PUESTO','WORN','@ONME'): return [('ISAT',o,ge.WORN)]
    if u in ('NADA','NOWHERE','@NOWHERE'): return [('ISAT',o,ge.NOWHERE)]
    if s in ctx.locs:                  return [('ISAT',o,ctx.locs[s])]
    if s.startswith('#'):              return [('ISIN',o,ctx.obj(s))]
    return [('ISAT',o,ctx.loc(s))]

def cond_rpn(a,ctx):
    t=a[0]
    if t=='pred':
        nm=a[1]; args=a[2]
        if nm not in PREDMAP: raise ValueError('pred no soportado: '+nm)
        op=PREDMAP[nm]
        if nm in ('AT','NOTAT'): return [(op,ctx.loc(args[0]))]
        if nm in ('ZERO','NOTZERO'): return [(op,ctx.var(args[0]))]
        if nm=='DARK': return [('DARK',)]
        if nm=='ISAT': return _isat_rpn(ctx,ctx.obj(args[0]),args[1])
        if nm=='CHANCE': return [('CHANCE',int(args[0])&0xFF)]
        if nm=='TIMER': return [('TIMER',ctx.timers.get(str(args[0]).upper(),0),int(args[1])&0xFF)]
        if nm in ('WORN','NOTWORN'): return [(op,ctx.obj(args[0]))]
        # '*' cualquiera, '_' ninguna (VERB _: PARSE de una orden sin verbo).
        # Hasta la 3.0, una palabra larga (VERB EXAMINAR, NOUN1 LINTERNA) no
        # se encontraba y valia 0: NOUN1 0 es "no hay nombre". Una que no esta
        # en el vocabulario no se cumple nunca, como en PC.
        if nm in ('VERB','NOUN1','NOUN2'):
            w=str(args[0])
            if w in ('*','_'): return [(nm,255 if w=='*' else 254)]
            v=_palabra_id(ctx,w,(ctx.verbs,) if nm=='VERB' else (ctx.nouns,))
            if v is None:
                ctx.warnings.append('%s %s: no esta en el vocabulario; la condicion '
                                    'no se cumple nunca' % (nm,w))
                return [('CONST',0)]
            return [(nm,v)]
        return [(op,ctx.obj(args[0]))]              # CARRIED/PRESENT/ABSENT/NOTCARR
    if t=='cmp':
        op=a[1]
        # #obj.isat = destino (@sala, @INVEN, @ONME, @NOWHERE o #contenedor)
        for izq,der in ((a[2],a[3]),(a[3],a[2])):
            if _es_prop(izq) and str(izq[1]).partition('.')[2].lower() in ('isat','loc','location'):
                dst=str(der[1]) if der[0]=='var' else ''
                if (op not in ('=','==','<>','!=') or not (dst.startswith(('@','#'))
                        or dst.upper() in ('INVEN','PUESTO','NADA','WORN','NOWHERE','AQUI'))):
                    raise ValueError('%s solo admite = o <> con un destino' % izq[1])
                rpn=_isat_rpn(ctx,ctx.obj(str(izq[1]).partition('.')[0]),der[1])
                return rpn+([('NOT',)] if op in ('<>','!=') else [])
        l=expr_rpn(a[2],ctx); r=expr_rpn(a[3],ctx)
        if op in ('<=',): return l+r+[('GT',),('NOT',)]
        if op in ('>=',): return l+r+[('LT',),('NOT',)]
        return l+r+[(CMP[op],)]
    if t=='or':
        subs=a[1]; out=cond_rpn(subs[0],ctx)
        for s in subs[1:]: out+=cond_rpn(s,ctx)+[('OR',)]
        return out
    if t=='and':
        subs=a[1]; out=cond_rpn(subs[0],ctx)
        for s in subs[1:]: out+=cond_rpn(s,ctx)+[('AND',)]
        return out
    if t=='not': return cond_rpn(a[1],ctx)+[('NOT',)]
    raise ValueError('cond no soportada: %r'%(a,))

def _string(ln):
    m=re.search(r'"([^"]*)"',ln)
    return m.group(1) if m else ''

def gather_if(lines,i):
    """devuelve (then_lines, else_lines|None, next_i) tras un IF (lines[i:])."""
    then,els=[],None; cur=then; depth=0
    while i<len(lines):
        ln=lines[i].strip(); up=ln.upper()
        if up.startswith('IF'): depth+=1; cur.append(lines[i]); i+=1; continue
        if up.startswith('ENDIF'):
            if depth==0: return then,els,i+1
            depth-=1; cur.append(lines[i]); i+=1; continue
        if up.startswith('ELSE') and depth==0:
            els=[]; cur=els; i+=1; continue
        cur.append(lines[i]); i+=1
    return then,els,i

def _print_rpn(texto, ctx):
    """PRINT "...{_VARIABLE}..." -> mensaje, variable, mensaje, variable...

    Los exports BASIC parten el texto por las llaves y concatenan STR$(v). Aqui
    se hace lo mismo con condacts: el primer trozo va como MESSAGE (que es el
    que mete el salto de linea de delante), los siguientes como MES, y cada
    variable como PRVAR. Un nombre que el juego no declara se deja tal cual,
    con sus llaves, que es lo que hacia el motor antes de existir PRVAR.
    """
    # {#objeto} es su nombre (PRNAME): con DOALL, PRINT "Llevas {#DOALL}."
    partes = re.split(r'\{(#[A-Za-z0-9_]+|[A-Z_][A-Z0-9_]*)\}', texto)
    if len(partes) == 1:
        mi = ctx.msg(texto)
        return bytes([COP['MESSAGE'], mi & 0xFF, (mi >> 8) & 0xFF])
    out = bytearray()
    primero = True                      # el salto de linea aun no ha salido
    pendiente = ''
    for i, p in enumerate(partes):
        if i % 2 == 0:
            pendiente += p
            continue
        es_obj = p.startswith('#')
        if es_obj:
            try:
                ob = ctx.obj(p)
            except KeyError:
                ob = None
            if ob is None or (ob != DOALL_OBJ and p.upper() not in
                              {str(k).upper() for k in getattr(ctx, 'objdata', {})}):
                pendiente += '{%s}' % p     # objeto desconocido: literal
                continue
        elif (p.upper().replace('_', '') not in ctx.vars and
              p.upper().replace('_', '') not in ('PUNTOS', 'TURNOS', 'LLEVARMAX', 'PESOACT')):
            # variable desconocida: literal (las cuatro del sistema valen siempre,
            # como en PC, aunque el juego no las declare)
            pendiente += '{%s}' % p
            continue
        if pendiente:
            mi = ctx.msg(pendiente)
            out += bytes([COP['MESSAGE'] if primero else COP['MES'],
                          mi & 0xFF, (mi >> 8) & 0xFF])
            pendiente = ''
        elif primero:
            out += bytes([COP['NEWLINE']])
        primero = False
        if es_obj:
            out += bytes([ge.COP_EXTRA['PRNAME'], ob & 0xFF])
        else:
            out += bytes([ge.COP_EXTRA['PRVAR'], ctx.var(p)])
    if pendiente or primero:
        mi = ctx.msg(pendiente)
        out += bytes([COP['MESSAGE'] if primero else COP['MES'],
                      mi & 0xFF, (mi >> 8) & 0xFF])
    return bytes(out)


def compile_stmt(ln, up, ctx):
    # Subrutinas: CALL nombre salta al cuerpo de SUB nombre ... ENDSUB y
    # RETURN sale de el antes de su final (ver paws_lang.separa_subs)
    _pal=up.split()
    if _pal and _pal[0]=='CALL':
        if len(_pal)<2: raise ValueError('CALL sin nombre de subrutina')
        if _pal[1] not in ctx.subs: raise ValueError('CALL: no hay ninguna SUB %s' % ln.split()[1])
        return bytes([ge.COP_EXTRA['CALL'], ctx.subs[_pal[1]] & 0xFF])
    if up=='RETURN':
        return bytes([ge.COP_EXTRA['RETURN']])
    # PARSE: la orden del jugador (JUAN, COGE LA LLAVE) pasa a ser la frase
    if up=='PARSE':
        return bytes([ge.COP_EXTRA['PARSE']])
    if up.startswith('PRINT'):
        return _print_rpn(translit(_string(ln)), ctx)
    if up.startswith('LET'):
        # LET #obj.propiedad = 0/1: las tres que el motor nativo guarda en RAM,
        # con sus condacts. Las demas (peso, fijo, fuente de luz...) no tienen
        # sitio en el motor: error claro en vez de una variable fantasma.
        mp=re.match(r'LET\s+(#\w+)\.(\w+)\s*=\s*(.+)$',ln.strip(),re.I)
        if mp:
            o=ctx.obj(mp.group(1)); p=mp.group(2).lower(); val=mp.group(3).strip()
            pares={'lit':('LIT','UNLIT'),'open':('OPEN','CLOSE'),'locked':('LOCK','UNLOCK')}
            if p in pares and re.fullmatch(r'\d+',val):
                return bytes([ge.COP_EXTRA[pares[p][0 if int(val) else 1]], o])
            raise ValueError('LET %s.%s = %s: en las maquinas nativas solo se pueden asignar '
                             'lit, open y locked, con 0 o 1' % (mp.group(1),mp.group(2),val))
        m=re.match(r'LET\s+(\w+)\s*=\s*(.+)',ln,re.I)
        v=ctx.var(m.group(1)); eb=ge.enc_expr(expr_rpn(pl.parse_expr(m.group(2)),ctx))
        return bytes([26,v])+eb
    if up.startswith('GOTO'):  return bytes([COP['GOTO'],ctx.loc(ln.split()[1])])
    if up.startswith('CREATE') or up.startswith('DROP') or (up.startswith('PUT') and not up.startswith('PUTIN')):
        # CREATE/PUT/DROP #obj [destino]. Sin destino, el objeto va a la
        # localizacion actual (CREATE/DROP del motor). Con destino -una
        # localizacion o INVEN/PUESTO/NADA- es un PLACE: hasta v2.8 el
        # destino se ignoraba y "CREATE #credencial INVEN" dejaba la
        # credencial en el suelo de la trastienda.
        a=ln.split()
        if len(a)>=3 and a[2].upper() in ('AQUI','@AQUI'):
            return bytes([COP['CREATE'],ctx.obj(a[1])])
        if len(a)>=3:
            return bytes([COP['PLACE'],ctx.obj(a[1]),_destval(ctx,a[2])&0xFF])
        return bytes([COP['CREATE' if up.startswith('CREATE') else 'DROP'],ctx.obj(a[1])])
    if up.startswith('DESTROY'):return bytes([COP['DESTROY'],ctx.obj(ln.split()[1])])
    if up.startswith('GET'):   return bytes([COP['GET'],ctx.obj(ln.split()[1])])
    if up.startswith('ADDSCORE'):
        try: n=int(ln.split()[1])
        except: n=1
        # suma n a PUNTOS y muestra "[+n puntos]" (c_addscore en el motor).
        return bytes([ge.COP_EXTRA['ADDSCORE'], ctx.var('PUNTOS'), n&0xFF])
    # MATCH y END NO son lo mismo. MATCH dice "esta entrada ha acertado, no
    # sigas mirando" (DONE). END acaba la partida, y hasta v2.53 se compilaba
    # tambien a DONE: el texto del final salia y el juego seguia pidiendo
    # ordenes, o sea que en maquina real no habia forma de terminar.
    if up.startswith('MATCH'): return bytes([COP['DONE']])
    if up == 'END' or up.startswith('END '):     # END exacto: ni ENDIF ni ENDON
        return bytes([ge.COP_EXTRA['ENDGAME'], ctx.var('PUNTOS')])
    # --- comandos de pantalla/tiempo: equivalentes CPC en el motor nativo ---
    # Color Spectrum (0-7) -> color firmware CPC mas parecido (versiones vivas).
    _ZX2CPC = (0, 2, 6, 8, 18, 20, 24, 26)
    def _ints(s):
        out=[]
        for p in s.replace(',', ' ').split():
            try: out.append(int(p))
            except: pass
        return out
    def _col(v):
        return _ZX2CPC[v & 7] if isinstance(v, int) else 0
    CX = ge.COP_EXTRA
    if up.startswith('BORDER'):
        n=_ints(ln[6:]); return bytes([CX['BORDER'], _col(n[0]) if n else 0])
    if up.startswith('PAPER'):
        n=_ints(ln[5:]); return bytes([CX['PAPER'], _col(n[0]) if n else 0])
    if up.startswith('INK'):
        n=_ints(ln[3:]); return bytes([CX['INK'], _col(n[0]) if n else 26])
    # Tres condacts que el motor lleva soportando desde siempre -- sus opcodes
    # estan en COP -- y que nadie habia cableado al lenguaje del autor: se
    # compilaban a NADA y la sentencia desaparecia del binario con un aviso que
    # no siempre se ve.
    if up == 'DESC' or up.startswith('DESC '):
        return bytes([COP['DESC']])
    if up == 'NEWLINE' or up.startswith('NEWLINE '):
        return bytes([COP['NEWLINE']])
    if up == 'QUIT' or up.startswith('QUIT '):
        return bytes([CX['QUIT']])
    if up.startswith('SCR ') or up == 'SCR':
        import capabilities
        args = ln[3:].split()
        sala, n = capabilities.partes_scr(args[0] if args else '',
                                          ' '.join(args[1:]) if len(args) > 1 else '')
        lista = [x.lower() for x in getattr(ctx, 'scrlist', [])]
        if not n or n.lower() not in lista:
            ctx.warnings.append('SCR: pantalla no encontrada %r' % ln[3:].strip())
            return b''
        idx = lista.index(n.lower()) & 0xFF
        if sala is None:
            return bytes([CX['SCR'], idx])
        if sala not in ctx.locs:
            ctx.warnings.append('SCR: localizacion desconocida %r' % sala)
            return b''
        return bytes([CX['SCRLOC'], ctx.locs[sala] & 0xFF, idx])
    if up.startswith('SAMPLE'):
        import fx_engine
        idx = fx_engine.fx_index(getattr(ctx, 'smplist', []), ln[6:].strip())
        if not idx:
            ctx.warnings.append('SAMPLE: muestra no encontrada %r' % ln[6:].strip())
        return bytes([CX['SAMPLE'], idx & 0xFF])
    if up.startswith('BRIGHT'):
        n=_ints(ln[6:]); return bytes([CX['BRIGHT'], 1 if (n and n[0]) else 0])
    if up.startswith('FLASH'):
        n=_ints(ln[5:]); return bytes([CX['FLASH'], 1 if (n and n[0]) else 0])
    if up.startswith('INVERSE'):
        n=_ints(ln[7:]); return bytes([CX['INVERSE'], 1 if (n and n[0]) else 0])
    if up.startswith('PAUSE'):
        n=_ints(ln[5:]); return bytes([CX['PAUSE'], (n[0] & 0xFF) if n else 0])
    if up.startswith('CLS'):
        return bytes([CX['CLS']])
    if up.startswith('TIMER_START'):
        return bytes([CX['TSTART'], ctx.timers.get(ln.split()[1].upper(),0)])
    if up.startswith('TIMER_STOP'):
        return bytes([CX['TSTOP'], ctx.timers.get(ln.split()[1].upper(),0)])
    if up.startswith('TIMER_RESET'):
        return bytes([CX['TRESET'], ctx.timers.get(ln.split()[1].upper(),0)])
    if up.startswith('SCORE'):
        return bytes([CX['SCORE'], ctx.var('PUNTOS')])
    if up.startswith('WEAR'):
        return bytes([CX['WEAR'], ctx.obj(ln.split()[1])])
    if up.startswith('REMOVE'):
        return bytes([CX['REMOVE'], ctx.obj(ln.split()[1])])
    if up.startswith('UNLIT'):
        return bytes([CX['UNLIT'], ctx.obj(ln.split()[1])])
    if up.startswith('LIT'):
        return bytes([CX['LIT'], ctx.obj(ln.split()[1])])
    if up.startswith('OPEN'):
        return bytes([CX['OPEN'], ctx.obj(ln.split()[1])])
    if up.startswith('CLOSE'):
        return bytes([CX['CLOSE'], ctx.obj(ln.split()[1])])
    if up.startswith('UNLOCK'):
        return bytes([CX['UNLOCK'], ctx.obj(ln.split()[1])])
    if up.startswith('LOCK'):
        return bytes([CX['LOCK'], ctx.obj(ln.split()[1])])
    if up.startswith('PUTIN'):
        a=ln.split()
        return bytes([CX['PUTIN'], ctx.obj(a[1]), ctx.obj(a[2])])
    if up.startswith('TAKEOUT'):
        return bytes([CX['TAKEOUT'], ctx.obj(ln.split()[1])])
    if up.startswith('PLAY'):
        import fx_engine
        idx=fx_engine.fx_index(getattr(ctx,'fxlist',[]), ln[4:].strip())
        if not idx:
            ctx.warnings.append('PLAY: efecto no encontrado %r'%ln[4:].strip())
        return bytes([CX['PLAY'], idx & 0xFF])
    raise ValueError('sentencia no soportada: '+ln.split()[0])

def gather_doall(lines,i):
    """Las lineas del cuerpo de un DOALL hasta su ENDDOALL (con los DOALL de
    dentro), y el indice detras del ENDDOALL."""
    depth=0; cuerpo=[]
    while i<len(lines):
        w=(lines[i].strip().split() or [''])[0].upper()
        if w=='DOALL': depth+=1
        elif w=='ENDDOALL':
            if depth==0: return cuerpo,i+1
            depth-=1
        cuerpo.append(lines[i]); i+=1
    return cuerpo,i

def compile_lines(lines,ctx):
    out=bytearray(); i=0
    while i<len(lines):
        ln=lines[i].strip()
        if not ln or ln.upper()=='REM' or ln.upper().startswith('REM '): i+=1; continue
        up=ln.upper()
        _w=up.split()[0]
        if _w=='DOALL':
            # DOALL destino ... ENDDOALL (ver c_doall en el motor)
            i+=1
            cuerpo,i=gather_doall(lines,i)
            _a=ln.split()
            try:
                if len(_a)<2: raise ValueError('DOALL sin destino')
                ce=ge.enc_expr(_isat_rpn(ctx,DOALL_OBJ,_a[1]))
            except Exception as ex:
                ctx.warnings.append('DOALL %r: %s'%(ln[5:].strip()[:30],ex)); continue
            cb=compile_lines(cuerpo,ctx)
            if len(cb)>255:
                raise ValueError('DOALL %s: el cuerpo compila a %d bytes y el motor admite '
                                 '255: pasa una parte a una SUB' % (_a[1],len(cb)))
            out+=bytes([ge.COP_EXTRA['DOALL'],len(ce)])+ce+bytes([len(cb)])+cb+bytes([ge.COP_EXTRA['DNEXT']])
            continue
        if _w=='ENDDOALL': i+=1; continue
        if up.startswith('IF'):
            i+=1
            cond=ln[2:].strip()
            if cond.upper().endswith('THEN'): cond=cond[:-4].strip()
            tl,el,i=gather_if(lines,i)
            tb=compile_lines(tl,ctx)
            try:
                ce=ge.enc_expr(cond_rpn(pl.parse_condition(cond),ctx))
            except Exception as ex:
                ctx.warnings.append('IF %r: %s'%(cond[:40],ex)); continue
            # el salto del IF y el del ELSE son de un byte: un cuerpo mas largo
            # hacia fallar la exportacion con 'bytes must be in range(0, 256)'
            eb=compile_lines(el,ctx) if el is not None else None
            body=tb+bytes([28,len(eb)]) if eb is not None and len(eb)<256 else tb
            for _parte,_que in ((body,'IF'),(eb or b'','ELSE')):
                if len(_parte)>255:
                    raise ValueError('IF %s: el bloque %s compila a %d bytes y el motor '
                                     'admite 255: pasa una parte a una SUB'
                                     % (cond[:30],_que,len(_parte)))
            if eb is not None:
                out+=bytes([27,len(body)])+ce+body+eb
            else:
                out+=bytes([27,len(tb)])+ce+tb
            continue
        if up.startswith('ELSE') or up.startswith('ENDIF'): i+=1; continue
        i+=1
        try: out+=compile_stmt(ln,up,ctx)
        except Exception as ex: ctx.warnings.append('%r: %s'%(ln[:34],ex))
    return bytes(out)


def _on_groups(rest):
    groups=[]; i=0; n=len(rest)
    while i<n:
        while i<n and rest[i]==' ': i+=1
        if i>=n: break
        if rest[i]=='(':
            j=rest.find(')',i)
            inner=rest[i+1:j]
            groups.append([w for w in inner.split() if w.upper()!='OR'])
            i=j+1
        else:
            j=i
            while j<n and rest[j]!=' ': j+=1
            groups.append([rest[i:j]]); i=j
    return groups

# El verbo '*' de una cabecera ON (cualquiera o ninguno) en la tabla de
# respuestas: recolecta numera las direcciones 1-6 y el resto desde el 10, asi
# que el 7 no es ningun verbo. run_response (rr_chk) lo deja pasar.
VERBO_TODOS=7

def compile_responses(text, ctx, vocab_id):
    lines=text.split('\n'); entries=[]; i=0
    while i<len(lines):
        ln=lines[i].strip(); i+=1
        if not ln.upper().startswith('ON '): continue
        groups=_on_groups(ln[3:].strip())
        verbs=groups[0] if groups else ['_']
        nouns=groups[1] if len(groups)>1 else ['*']
        # La tercera ranura es el SEGUNDO sustantivo y hasta ahora se tiraba,
        # asi que 'ON COGER PASE _' casaba con "coger pase embarque" igual que
        # el export de 128K no lo hacia. Comodines del manual: '_' es hueco
        # vacio (no puede haber palabra) y '*' cualquiera o ninguna.
        nouns2=groups[2] if len(groups)>2 else ['*']
        body=[]
        while i<len(lines) and not lines[i].strip().upper().startswith('ENDON'):
            body.append(lines[i]); i+=1
        i+=1
        bc=compile_lines(body,ctx)
        def _ranura(w):
            if w=='_': return 254        # hueco vacio
            if w=='*': return 255        # cualquier palabra o ninguna
            return vocab_id(w,'noun')
        for v in verbs:
            for n in nouns:
                for n2 in nouns2:
                    # '_' es sin verbo (0) y '*' cualquiera o ninguno
                    # (VERBO_TODOS); hasta la 3.2 los dos eran 0 y ON * X
                    # solo casaba sin verbo, al reves que en PC.
                    vid=(0 if v=='_' else VERBO_TODOS if v=='*'
                         else vocab_id(v,'verb'))
                    r1=_ranura(n); r2=_ranura(n2)
                    # Una palabra que no esta en el vocabulario no casa nunca
                    # (como en PC): la entrada sobra. Antes valia 0, que en un
                    # hueco de nombre es "la regla no pide nada" y casaba con
                    # cualquier cosa.
                    if None in (vid,r1,r2):
                        ctx.warnings.append('ON %s: %s no esta en el vocabulario; '
                                            'la regla no casara nunca'
                                            % (ln[3:].strip()[:40],
                                               [w for w,x in ((v,vid),(n,r1),(n2,r2)) if x is None][0]))
                        continue
                    entries.append((vid,r1,r2,bc))
    return entries

import spectrum_export as _sx
def translit(t):
    # Texto de DISPLAY para el motor CPC. Conserva los acentos soportados (espa\u00f1ol
    # o portugu\u00e9s seg\u00fan el idioma) usando translit_disp (c\u00f3digos 144-159) y los
    # desplaza a 224-239, fuera del rango de tokens de compresi\u00f3n (128-223).
    if t is None: return ''
    return desplaza_acentos(_sx.translit_disp(t))

def desplaza_acentos(s):
    """Segunda mitad de translit(): sube los acentos de 144-159 a 224-239, fuera
    del rango de tokens de compresion. Para texto que YA paso por translit_disp
    (p. ej. lo que devuelve spectrum_export.parrafos): pasarlo otra vez por
    translit_disp convierte cada acento en '?'."""
    return ''.join(chr(ord(ch)+80) if 144<=ord(ch)<160 else ch for ch in s)

def compile_game(c, sysm, width=40, filas=0, ficha=None, imagen_intro=False, obj_desc=True,
                 intro_scr=False):
    # intro_scr: la plataforma tiene una imagen 'intro' en tira (lo comprueba
    # cada exportador con sus carpetas). Solo cuenta si hay imagen_intro: la
    # presentacion la pinta en vez de la de la sala inicial (SCRINTRO).
    g=c.game
    # idioma para los acentos (es/pt). Fija el set de acentos de translit_disp.
    lang=str((getattr(c,'meta',{}) or {}).get('language','') or '').lower()
    _sx._PT_LANG = lang.startswith('pt')
    messages=[translit(m) for m in sysm]; NSYS=len(messages)
    # Textos repetidos, una sola vez: dos objetos que se llaman igual (el mismo
    # PNJ despierto y dormido) o un PRINT que repite una descripcion comparten
    # el mensaje. Los de sistema no entran: van en indices fijos.
    _vistos={}
    def _msg(t):
        t=translit(t)
        if t in _vistos: return _vistos[t]
        i=len(messages); messages.append(t); _vistos[t]=i; return i
    # localizaciones por id (1-based -> 0-based)
    loc_by_id=sorted(c.locidx.items(), key=lambda kv: kv[1])
    locations=[]
    for name,_id in loc_by_id:
        L=g['locations'][name]
        di=_msg(L.get('description',''))
        # Nombre de la localizacion, en mayusculas como en los exports BASIC.
        _nm=str(L.get('name') or name)
        li=_msg(_nm.upper())
        exits=[]
        for d,dest in (L.get('exits') or {}).items():
            if dest and dest in c.locidx:
                vd=c.verbid.get(d.upper())
                if vd: exits.append((vd, c.locidx[dest]-1))
        locations.append({'desc':di,'name':li,'exits':exits,
                          'dark':1 if L.get('dark') else 0})
    # objetos por id
    obj_by_id=sorted(c.objidx.items(), key=lambda kv: kv[1])
    objects=[]
    for name,_id in obj_by_id:
        O=g['objects'][name]
        ni=_msg(O.get('name',''))
        # Mensaje inicial del objeto: lo que se imprime al mirar la sala en vez de
        # "Aqui hay <nombre>". En los objetos fijos (escenario, PNJ) es ademas lo
        # unico que los hace visibles.
        _im=(O.get('initial_message') or '').strip()
        ii=0
        if _im:
            ii=_msg(_im)
        # Descripcion (lo que imprime EXAMINAR). Hasta v2.10 no se compilaba y
        # EXAMINAR solo daba el nombre. obj_desc=False la deja fuera: el 48K
        # y el CPC lo hacen cuando no cabe en el mapa plano.
        _de=(O.get('description') or '').strip() if obj_desc else ''
        di=0
        if _de:
            di=_msg(_de)
        noun=c.nounid.get(O.get('noun','') or '',0)
        lname=O.get('location')
        attrs=[str(a).lower() for a in (O.get('attributes') or [])]
        # Estos flags solo tienen sentido segun el tipo de objeto (el editor escribe
        # TODOS los campos por defecto, p.ej. open=True en cualquier objeto).
        is_cont=bool(O.get('container') or O.get('openable'))
        is_light=bool(O.get('light_source') or O.get('light'))
        incont=0
        # Las ubicaciones especiales, con arroba y sin ella (@INVEN / INVEN,
        # @ONME / PUESTO, @NOWHERE / NADA). Hasta la 3.0 solo se miraba 'worn',
        # y un objeto con location '@INVEN' empezaba en ninguna parte: la
        # linterna de El Faro no estaba en el inventario y el juego no se podia
        # acabar en ninguna maquina nativa (en PC si).
        _lu=str(lname).upper() if lname else ''
        if O.get('worn') or _lu in ('@ONME','ONME','PUESTO','WORN'):
            loc=ge.WORN
        elif _lu in ('@INVEN','INVEN'):
            loc=ge.CARRIED
        elif lname in c.locidx:
            loc=c.locidx[lname]-1
        elif lname in c.objidx:                # empieza dentro de un contenedor
            loc=ge.CONTAINED; incont=c.objidx[lname]   # OBJIN = (contenedor 0-based)+1
        else:
            loc=ge.NOWHERE
        fixed=1 if ('fixed' in attrs or O.get('fixed')) else 0   # no cogible
        light=1 if is_light else 0
        lit=1 if (is_light and O.get('lit')) else 0
        op=1 if (is_cont and O.get('open')) else 0
        lk=1 if (is_cont and O.get('locked')) else 0
        wt=int(O.get('weight',0) or 0)&0xFF
        # PONERSE, ABRIR y METER (los verbos de serie, como en el interprete)
        attr=((1 if O.get('wearable') else 0) | (2 if O.get('openable') else 0)
              | (4 if O.get('container') else 0))
        _key=O.get('key')
        key=c.objidx.get(_key,0) if _key else 0    # la llave + 1 (0 = no tiene)
        try: cap=max(0,int(O.get('capacity',0) or 0))
        except (TypeError,ValueError): cap=0
        objects.append({'name':ni,'init':ii,'desc':di,'noun':noun,'loc':loc,'fixed':fixed,
                        'light':light,'lit':lit,'open':op,'locked':lk,'incont':incont,
                        'weight':wt,'attr':attr,'key':key,'cap':cap})
    # contexto con indices de recolecta
    if len(c.vars)>ge.NVAR_MAX:
        raise ValueError('las maquinas admiten %d variables como mucho, y el juego '
                         'declara %d (contando las del sistema)'%(ge.NVAR_MAX,len(c.vars)))
    # Verbos y nombres van numerados con un byte. Verbos: 1-254 (el 255 cierra
    # la tabla de respuestas y es el comodin *). Nombres: 1-253 (254 y 255 son
    # los comodines _ y *). Pasarse no daba error: el numero se salia del byte,
    # caia en un comodin u otra palabra y esa palabra dejaba de entenderse.
    # (recolecta numera las direcciones 1-6 y el resto desde el 10: el 7, el 8
    # y el 9 no se usan, asi que caben 251 verbos distintos)
    _nverb=len(set(c.verbid.values()))
    if c.verbid and max(c.verbid.values())>254:
        raise ValueError('las maquinas admiten 251 verbos distintos como mucho '
                         '(contando las 6 direcciones y los de serie), y el juego '
                         'tiene %d. Junta como sinonimos los verbos que hagan lo '
                         'mismo.'%_nverb)
    _nnoun=len(set(c.nounid.values()))
    if c.nounid and max(c.nounid.values())>253:
        raise ValueError('las maquinas admiten 253 nombres distintos como mucho '
                         '(los de los objetos, los del vocabulario y TODO), y el '
                         'juego tiene %d. Junta como sinonimos los nombres que '
                         'signifiquen lo mismo.'%_nnoun)
    ctx=Ctx(msgbase=len(messages)); ctx.strict=True
    ctx.msgmap.update(_vistos)          # un PRINT igual que un texto fijo, lo reusa
    ctx.vars={k.upper().replace('_',''):i for i,k in enumerate(c.vars.keys())}
    ctx.locs={name:(c.locidx[name]-1) for name in c.locidx}
    ctx.objs={name.upper():(c.objidx[name]-1) for name in c.objidx}
    ctx.objdata={str(name).upper():(O or {}) for name,O in (g.get('objects') or {}).items()}
    ctx.verbs={w.upper():vid for w,vid in c.verbalias.items()}
    ctx.nouns={w.upper():nid for w,nid in c.nounalias.items()}
    ctx.timers={str(tid).upper():i for i,tid in enumerate(getattr(c,'timids',[]))}
    ctx.fxlist=(g.get('fx') or [])      # para resolver PLAY "nombre" -> índice
    ctx.smplist=(g.get('samples') or [])   # idem para SAMPLE "nombre"
    import capabilities
    ctx.scrlist=capabilities.used_scr(g)   # SCR nombre -> indice, por orden de uso
    # La 'intro' va al final de la lista (no mueve los indices de las demas) y,
    # si el guion ya la usa con SCR intro, se reutiliza su indice.
    _intro_idx=None
    if (imagen_intro and intro_scr
            and ((getattr(c,'meta',{}) or {}).get('start_message') or '').strip()):
        _bajas=[n.lower() for n in ctx.scrlist]
        if capabilities.INTRO in _bajas:
            _intro_idx=_bajas.index(capabilities.INTRO)
        else:
            ctx.scrlist.append(capabilities.INTRO)
            _intro_idx=len(ctx.scrlist)-1
    # vocabulario
    # Una palabra que es verbo y nombre (CERRAR y CERRADURA en 5 letras, o los
    # nombres convertibles de un juego de DAAD) va de verbo con el bit 7 en el
    # tipo, y el 6 si es convertible, y su entrada de nombre justo detras: el
    # parser (pa_h) la toma de verbo si la frase no lo tiene y de nombre si ya
    # lo tiene, como PAWSInterpreter.parse. Hasta la 3.2 el verbo tapaba el
    # nombre: EXAMINAR CERRADURA se quedaba sin nombre, e I no casaba con
    # ON * I.
    import vocab_base as _vb
    _conv=_vb.convertibles(g, lambda w: _sx.translit(str(w)[:5]).upper())
    vocab=[]
    for w,vid in c.verbalias.items():
        t=2 if vid<=6 else 0
        nid=c.nounalias.get(w)
        if nid is None:
            vocab.append((w, vid, t)); continue
        vocab.append((w, vid, t|(0xC0 if w in _conv else 0x80)))
        vocab.append((w, nid, 1))
    for w,nid in c.nounalias.items(): vocab.append((w, nid, 1))
    # condacts
    cd=g.get('condacts',{})
    # Un juego de los de antes declara el verbo SALIR (el de abandonar): sus
    # cabeceras 'ON SALIR' son las de ACABAR, no las de SALIDAS.
    _legado_salir=any(str(k)[:5].upper()=='SALIR'
                      for k in ((g.get('vocabulary') or {}).get('verbs') or {}))
    ctx.objnoun={str(k).upper(): str((v or {}).get('noun') or '')
                 for k,v in (g.get('objects') or {}).items()}
    def vocab_id(word, tipo='verb'):
        # Igual que el interprete de PC (_canon_slot): '#objeto' vale por su
        # nombre ('ON cavar #arena' = 'ON cavar arena') y una palabra larga
        # por sus 5 primeras letras, que es lo que guarda el vocabulario. Hasta
        # la 3.0, 'ON COGER LINTERNA' daba 0 en las maquinas: la regla no
        # casaba nunca (verbo) o casaba con cualquier nombre.
        if _legado_salir and _sx.translit(word).upper()[:5]=='SALIR' and c.verbid.get('ACABA'):
            return c.verbid['ACABA']
        tablas=(c.verbalias,c.nounalias) if tipo=='verb' else (c.nounalias,c.verbalias)
        return _palabra_id(ctx, word, tablas)
    # Subrutinas: se sacan de todas las secciones antes de compilar nada, para
    # que CALL conozca los nombres aunque la SUB venga despues. Cada seccion
    # se compila luego sin sus bloques SUB.
    _secs={}; _subs={}
    for _k,_v in cd.items():
        if isinstance(_v,(list,tuple)) and _v and not isinstance(_v[0],str):
            continue
        _secs[_k],_ss=pl.separa_subs(_v or '')
        for _n,_cu in _ss.items(): _subs.setdefault(_n,_cu)
    if len(_subs)>pl.SUB_MAX:
        raise ValueError('las maquinas admiten %d subrutinas como mucho, y el '
                         'juego trae %d' % (pl.SUB_MAX, len(_subs)))
    ctx.subs={_n:_i for _i,_n in enumerate(_subs)}
    subs=[compile_lines(_cu, ctx) for _cu in _subs.values()]
    def _sec(k): return '\n'.join(_secs.get(k) or [])
    responses=compile_responses(_sec('responses'), ctx, vocab_id)
    before=compile_lines(_sec('before_turn').split('\n'), ctx)
    after=compile_lines(_sec('after_turn').split('\n'), ctx)
    # on_enter de cada localizacion: un solo bloque, "IF AT @x THEN <on_enter de
    # @x> ENDIF" por cada sala que lo tenga, que el motor corre al andar (tras
    # describir), al empezar (la sala inicial) y en cada GOTO, en el sitio:
    # cuando lo hace el interprete de PC.
    #
    # Hasta la v2.53 on_enter NO se compilaba, y hasta la 3.0 iba al final de
    # after_turn con el predicado ENTERED delante, o sea al cerrar el turno: tras
    # los temporizadores y lo demas, y el de la sala inicial despues de la
    # primera orden.
    onenter=b''
    for _nom, _lid in loc_by_id:
        _oe = (g['locations'][_nom] or {}).get('on_enter')
        if isinstance(_oe, (list, tuple)):
            _oe = chr(10).join(str(x) for x in _oe)
        if not (_oe or '').strip():
            continue
        _cuerpo = compile_lines(str(_oe).split(chr(10)), ctx)
        if not _cuerpo:
            continue
        if len(_cuerpo) > 255:
            raise ValueError('el on_enter de %s compila a %d bytes y el motor admite 255: '
                             'pasa una parte a una SUB' % (_nom, len(_cuerpo)))
        _cond = ge.enc_expr([('AT', _lid - 1)])
        # mismo formato que emite compile_lines para un IF: [27, len(cuerpo)]
        # + condicion + cuerpo
        onenter += bytes([ge.COP_EXTRA['IF'], len(_cuerpo)]) + _cond + _cuerpo
    onstart=compile_lines(_sec('on_start').split('\n'), ctx)
    # Inicializa las variables a su valor inicial al arrancar. El motor pone todos
    # los flags a 0, pero el juego espera valores como HORA_H=3 o LLEVAR_MAX=100.
    # Se prepone un LET (flag,valor) por cada variable con valor inicial != 0, igual
    # que hace la version de Spectrum.
    init_lets=bytearray()
    for i,val in enumerate(c.vars.values()):
        v=int(val) if isinstance(val,(int,float)) else 0
        if v:
            init_lets+=bytes([ge.COP['LET'], i & 0xFF, v & 0xFF])
    onstart=bytes(init_lets)+bytes(onstart)
    # Mensaje inicial (metadata.start_message). El motor nativo nunca lo mostraba:
    # solo lo hacian el interprete y los exports BASIC. Va DESPUES de on_start y
    # antes de describir la sala, que es el orden del export de Spectrum, y
    # termina con PAUSE 0 (espera tecla) para que dé tiempo a leerlo.
    _ini=_sx.parrafos((getattr(c,'meta',{}) or {}).get('start_message',''))
    if _ini:
        # Paginado del mensaje inicial. 'filas' = 0 significa que la plataforma ya
        # para sola cada pantalla (es el caso del Next nativo, que cuenta lineas y
        # espera tecla al desplazar): entonces aqui NO se corta nada, se sueltan
        # los parrafos seguidos y el texto sube como en el export de 128K. Si se
        # cortara, se juntarian dos pausas distintas y ademas el CLS borraria lo
        # que se acababa de leer. Con filas > 0 (el CPC, que no tiene esa cuenta)
        # se corta cada tantas lineas para que no se escape el principio.
        _anc = max(20, int(width or 40))
        _filas = int(filas or 0)
        _usadas = 0
        _b = bytearray()
        if imagen_intro:
            # La imagen de la sala se pone AQUI, no en start: asi el on_start del
            # autor (que suele fijar borde, tinta y papel, y limpiar) ya ha
            # corrido, y no se ve el borde cambiar despues de pintar la imagen.
            # Si el juego trae imagen 'intro', esa en vez de la de la sala.
            if _intro_idx is not None:
                _b += bytes([ge.COP_EXTRA['SCRINTRO'], _intro_idx & 0xFF])
            else:
                _b += bytes([ge.COP_EXTRA['SHOWPIC']])
        for _p in _ini:
            if _filas:
                _n = 1 if not _p else (len(_p) + _anc - 1) // _anc
                if _usadas and _usadas + _n > _filas:
                    _b += bytes([ge.COP_EXTRA['PAUSE'], 0])
                    _b += bytes([ge.COP_EXTRA['CLS']])
                    _usadas = 0
                _usadas += _n
            _mi = ctx.msg(desplaza_acentos(_p))   # parrafos() ya translitero
            _b += bytes([ge.COP['MESSAGE'], _mi & 0xFF, (_mi >> 8) & 0xFF])
        _b += bytes([ge.COP_EXTRA['PAUSE'], 0])
        onstart = bytes(onstart) + bytes(_b)

    # Comando VERSION. VERSI ya esta en el vocabulario de serie, pero el motor
    # nativo no lo atendia y respondia "No entiendo". En vez de tocar la cabecera
    # de la base de datos y el dispatch (que llevan los verbos de sistema en
    # posiciones fijas), se sintetiza una respuesta 'ON version' que imprime la
    # ficha y hace MATCH. El que llama decide si hay ficha y que pone.
    if ficha:
        _vv=c.verbid.get('VERSI') or 0
        if _vv:
            _b=bytearray()
            for _l in ficha:
                _mi=ctx.msg(translit(_l))
                _b+=bytes([ge.COP['MESSAGE'],_mi&0xFF,(_mi>>8)&0xFF])
            _b+=bytes([ge.COP['DONE']])
            responses.append((_vv,0,bytes(_b)))
    # Comando SALIDAS, del mismo modo: una respuesta 'ON salidas' al final (las
    # del autor van antes y mandan) con el condact EXITS, la linea de salidas
    # de describe sin el resto.
    _vs=c.verbid.get('SALID') or 0
    if _vs:
        responses.append((_vs,0,bytes([ge.COP_EXTRA['EXITS'],ge.COP['DONE']])))
    # Comandos GRABAR y RECUPERAR, del mismo modo: respuestas al final con
    # RAMSAVE y RAMLOAD, que llevan sus dos mensajes (el de exito y el de
    # fallo) del catalogo de mensajes del sistema, con lo que haya puesto el
    # autor en metadata['mensajes'].
    try:
        import mensajes as _mm
        _defm=_mm.defaults()
    except Exception:
        _defm={}
    _ovm=((getattr(c,'meta',{}) or {}).get('mensajes') or {})
    def _sysmsg(mid):
        return ctx.msg(translit(str(_ovm.get(mid) or _defm.get(mid) or '')))
    for _verbo,_op,_ok,_no in (('GRABA','RAMSAVE','grabada','no_grabar'),
                               ('RECUP','RAMLOAD','recuperada','sin_grabar')):
        _vid=c.verbid.get(_verbo) or 0
        if _vid:
            _m1,_m2=_sysmsg(_ok),_sysmsg(_no)
            responses.append((_vid,0,bytes([ge.COP_EXTRA[_op],_m1&0xFF,(_m1>>8)&0xFF,
                                            _m2&0xFF,(_m2>>8)&0xFF,ge.COP['DONE']])))
    # temporizadores: duracion, loop, activo inicial y on_expire compilado
    timers=[]
    for tid in getattr(c,'timids',[]):
        T=g['timers'][tid]
        oe=T.get('on_expire')
        if isinstance(oe,(list,tuple)): oe='\n'.join(str(x) for x in oe)
        exp=compile_lines((oe or '').split('\n'), ctx) if oe else b''
        timers.append({'dur':int(T.get('turns',10))&0xFF,
                       'loop':1 if T.get('loop') else 0,
                       'active':1 if T.get('active') else 0,
                       'expire':bytes(exp)})
    # PONERSE, QUITARSE, ABRIR, CERRAR, METER, SACAR y EXAMINAR: sus mensajes
    plantillas=_plantillas(g, ctx)
    messages=messages+ctx.messages
    # verbos de sistema
    def vid_of(*names):
        for n in names:
            if n in c.verbid: return c.verbid[n]
        return 0
    sysverbs={'look':vid_of('MIRAR','M'),'quit':vid_of('FIN','ACABA','SALIR'),
              'get':vid_of('COGER'),'drop':vid_of('DEJAR'),
              'inven':vid_of('INVEN','I'),'exam':vid_of('EXAMI','EXAM'),
              'say':vid_of('DECIR'),
              'poner':vid_of('PONER'),'quita':vid_of('QUITA'),'abrir':vid_of('ABRIR'),
              'cerra':vid_of('CERRA'),'meter':vid_of('METER'),'sacar':vid_of('SACAR')}
    # nombre que significa "todo" (para COGER/DEJAR TODO)
    vall=0
    for w in ('TODO','TODOS','TODAS','TODA','ALL'):
        if w in c.nounalias: vall=c.nounalias[w]; break
    # La localizacion de salida es metadata.start_location, como en el
    # interprete de PC. Hasta la v3.0 el motor nativo empezaba siempre en la
    # primera del YAML, y un juego con la salida en otra sala arrancaba en el
    # sitio equivocado. El id vale con arroba y sin ella.
    _st=str((getattr(c,'meta',{}) or {}).get('start_location') or '').strip()
    startloc=0
    for _cand in (_st, '@'+_st.lstrip('@'), _st.lstrip('@')):
        if _st and _cand in c.locidx:
            startloc=c.locidx[_cand]-1
            break
    else:
        if _st:
            ctx.warnings.append('start_location %s no es ninguna localizacion: '
                                'se empieza en la primera' % _st)
    info=dict(nmsg=len(messages),nloc=len(locations),nobj=len(objects),
              nvocab=len(vocab),nresp=len(responses),
              before=len(before),after=len(after),onstart=len(onstart),
              subs=sum(len(x)+2 for x in subs),
              warnings=ctx.warnings)
    return dict(messages=messages,locations=locations,vocab=vocab,objects=objects,
                responses=responses,startloc=startloc,sysverbs=sysverbs,width=width,
                proc_before=before,proc_after=after,proc_onstart=onstart,vall=vall,
                proc_onenter=onenter,
                subs=subs,plantillas=plantillas,
                font_acc=_font_block(),timers=timers,
                # indice de LLEVAR_MAX + 1 (0 = no hay): con 256 variables, el
                # 255 es una variable mas y no puede ser la marca de "no hay"
                llevarmax=(ctx.vars['LLEVARMAX']+1) if 'LLEVARMAX' in ctx.vars else 0,
                # PESO_ACT la calcula el motor al leerla (var_lee), como el PC
                pesoact=(ctx.vars['PESOACT']+1) if 'PESOACT' in ctx.vars else 0,
                # las que quedan al FINAL, con las que se haya inventado algun
                # condact: el motor reserva FLAGS a este tamano (tamanos_equ)
                nvars=_nvars_final(ctx),
                pantallas=list(ctx.scrlist)), info


def _plantillas(g, ctx):
    """Las plantillas de game_engine.PLANTILLAS, con el mismo texto que el
    interprete de PC (PAWSInterpreter._t): el del autor en metadata.mensajes y,
    si no, el de interpreter.MSGS en el idioma del juego. Cada una, en bytes:
    5 + mensaje (trozo de texto), 1 / 2 / 4 (un nombre de objeto), 3 + mensaje
    (la lista de lo que hay dentro, con ese separador) y 0 al final."""
    from interpreter import MSGS
    meta=(g.get('metadata') or {})
    ov=meta.get('mensajes') or {}
    lng=str(meta.get('language') or 'es').strip().lower()
    idx=(2 if lng.startswith(('pt','por')) else 1 if lng.startswith('en')
         else 3 if lng.startswith('ca') else 4 if lng.startswith('fr') else 0)
    out=[]
    for _nombre,mid,huecos in ge.PLANTILLAS:
        txt=ov.get(mid)
        if not txt:
            row=MSGS.get(mid) or ('',)
            txt=row[idx] if idx<len(row) else row[0]
        if mid=='contiene_inline':
            txt=' '+str(txt)        # va detras del nombre: "  - un saco (contiene: ...)"
        h=dict(ge.PLANTILLA_HUECOS); h.update(huecos or {})
        b=bytearray()
        for trozo in re.split(r'(\{[a-z]+\})',translit(str(txt))):
            m=re.fullmatch(r'\{([a-z]+)\}',trozo)
            if m and m.group(1) in h:
                if h[m.group(1)]==3:
                    sep=ctx.msg(', ')
                    b+=bytes([3,sep&0xFF,(sep>>8)&0xFF])
                else:
                    b.append(h[m.group(1)])
            elif trozo:
                mi=ctx.msg(trozo)
                b+=bytes([5,mi&0xFF,(mi>>8)&0xFF])
        b.append(0)
        out.append(bytes(b))
    return out

def _nvars_final(ctx):
    n=len(ctx.vars)
    if n>ge.NVAR_MAX:
        raise ValueError('las maquinas admiten %d variables como mucho, y el juego '
                         'usa %d (contando las del sistema y las que los condacts '
                         'usan sin declarar)'%(ge.NVAR_MAX,n))
    return n

def _font_block():
    # 16 glifos de acento (224-239) extraidos del font 8x8 (cpc_font), con trazo de
    # 2px que ya casa con el font de la ROM del CPC. El texto normal lo dibuja la
    # ROM; estos solo cubren las tildes.
    import cpc_font
    acc = _sx._ACC_CODE_PT if _sx._PT_LANG else _sx._ACC_CODE
    by_code = {code: ch for ch, code in acc.items()}
    block = bytearray()
    for code in range(144, 160):                 # acentos 144-159 -> 224-239
        ch = by_code.get(code)
        g = cpc_font.ACC.get(ch) if ch else None
        block += bytes(g) if g else bytes(8)
    return bytes(block)                          # 16*8 = 128 bytes
