#!/usr/bin/env python3
# Conferência X – impressora do escritório
# Roda na caixinha (Raspberry). Procura no Firebase as listas mandadas pelo app
# (days/imp_*, fila='escritorio', status='pendente'), imprime na impressora do CUPS
# e marca como impresso. Só usa a biblioteca padrão do Python.
import json, os, sys, time, shutil, subprocess, tempfile, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta

VERSAO = '1.0'
DIR = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.environ.get('IMP_CONFIG', os.path.join(DIR, 'config.json'))))
API_KEY = CFG['apiKey']; PROJ = CFG['projectId']; IMPRESSORA = CFG.get('impressora', 'EscritorioEpson')
AUTH_URL = os.environ.get('IMP_AUTH_URL', 'https://identitytoolkit.googleapis.com/v1')
TOKEN_URL = os.environ.get('IMP_TOKEN_URL', 'https://securetoken.googleapis.com/v1')
BASE = os.environ.get('IMP_FS_URL', 'https://firestore.googleapis.com/v1')
FS = BASE + '/projects/%s/databases/(default)/documents' % PROJ
INTERVALO = int(CFG.get('intervalo', 15))

def log(*a):
    print(datetime.now().strftime('%d/%m %H:%M:%S'), *a, flush=True)

def agora():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')

def http(method, url, body=None, token=None, form=False):
    data = None; h = {}
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode(); h['Content-Type'] = 'application/x-www-form-urlencoded'
        else:
            data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
    if token: h['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            t = r.read().decode() or '{}'
            return json.loads(t)
    except urllib.error.HTTPError as e:
        raise RuntimeError('HTTP %s: %s' % (e.code, e.read().decode()[:300]))

class Sessao:
    def __init__(self):
        self.token = None; self.refresh = None; self.expira = 0
    def get(self):
        if self.token and time.time() < self.expira - 300:
            return self.token
        if self.refresh:
            try:
                r = http('POST', TOKEN_URL + '/token?key=' + API_KEY, {'grant_type': 'refresh_token', 'refresh_token': self.refresh}, form=True)
                self.token = r['id_token']; self.refresh = r['refresh_token']; self.expira = time.time() + int(r.get('expires_in', 3600))
                return self.token
            except Exception as e:
                log('Não renovou o acesso, entrando de novo:', e)
        r = http('POST', AUTH_URL + '/accounts:signInWithPassword?key=' + API_KEY, {'email': CFG['email'], 'password': CFG['senha'], 'returnSecureToken': True})
        self.token = r['idToken']; self.refresh = r['refreshToken']; self.expira = time.time() + int(r.get('expiresIn', 3600))
        log('Conectado ao Firebase como', CFG['email'])
        return self.token
S = Sessao()

def val(v):
    if 'stringValue' in v: return v['stringValue']
    if 'integerValue' in v: return int(v['integerValue'])
    if 'doubleValue' in v: return v['doubleValue']
    if 'booleanValue' in v: return v['booleanValue']
    if 'nullValue' in v: return None
    if 'mapValue' in v: return {k: val(x) for k, x in v['mapValue'].get('fields', {}).items()}
    if 'arrayValue' in v: return [val(x) for x in v['arrayValue'].get('values', [])]
    return None

def consulta(filtros, limite):
    f = [{'fieldFilter': {'field': {'fieldPath': k}, 'op': 'EQUAL', 'value': {'stringValue': v}}} for k, v in filtros]
    q = {'structuredQuery': {'from': [{'collectionId': 'days'}], 'where': {'compositeFilter': {'op': 'AND', 'filters': f}} if len(f) > 1 else f[0], 'limit': limite}}
    r = http('POST', FS + ':runQuery', q, S.get())
    out = []
    for item in r if isinstance(r, list) else []:
        d = item.get('document')
        if d: out.append((d['name'], {k: val(x) for k, x in d.get('fields', {}).items()}))
    return out

def atualiza(nome, campos):
    mask = '&'.join('updateMask.fieldPaths=' + k for k in campos)
    body = {'fields': {k: ({'stringValue': v} if isinstance(v, str) else {'nullValue': None}) for k, v in campos.items()}}
    url = BASE + '/' + nome if nome.startswith('projects/') else FS + '/' + nome
    http('PATCH', url + '?' + mask, body, S.get())

def apaga(nome):
    http('DELETE', BASE + '/' + nome, None, S.get())

def navegador():
    for b in ('chromium', 'chromium-browser', 'google-chrome'):
        p = shutil.which(b)
        if p: return p
    return None

def html_para_pdf(html, pasta):
    arq = os.path.join(pasta, 'folha.html'); pdf = os.path.join(pasta, 'folha.pdf')
    open(arq, 'w', encoding='utf-8').write(html)
    nav = os.environ.get('IMP_CHROMIUM') or navegador()
    if nav:
        cmd = [nav, '--headless', '--disable-gpu', '--no-sandbox', '--no-first-run', '--disable-dev-shm-usage',
               '--no-pdf-header-footer', '--print-to-pdf-no-header', '--user-data-dir=' + os.path.join(pasta, 'perfil'),
               '--print-to-pdf=' + pdf, 'file://' + arq]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    elif shutil.which('wkhtmltopdf'):
        subprocess.run(['wkhtmltopdf', '-q', '--encoding', 'utf-8', arq, pdf], timeout=180)
    else:
        raise RuntimeError('caixinha sem o Chromium instalado')
    if not os.path.exists(pdf) or os.path.getsize(pdf) < 500:
        raise RuntimeError('não conseguiu montar a folha')
    return pdf

def imprime(pdf):
    if os.environ.get('IMP_SEM_IMPRIMIR'):
        shutil.copy(pdf, os.environ['IMP_SEM_IMPRIMIR']); return 'teste'
    r = subprocess.run(['lp', '-d', IMPRESSORA, '-o', 'media=A4', '-o', 'fit-to-page', pdf], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or 'erro no CUPS').strip()[:150])
    return r.stdout.strip()

def impressora_ok():
    if os.environ.get('IMP_SEM_IMPRIMIR'): return True, 'teste'
    r = subprocess.run(['lpstat', '-p', IMPRESSORA], capture_output=True, text=True)
    return r.returncode == 0 and 'disabled' not in r.stdout and 'desabilitad' not in r.stdout, r.stdout.strip()[:120]

def processa(nome, d):
    log('Imprimindo:', d.get('titulo'), '| por', d.get('por'))
    atualiza(nome, {'status': 'imprimindo'})
    try:
        with tempfile.TemporaryDirectory() as pasta:
            pdf = html_para_pdf(d.get('html') or '<p>Folha vazia</p>', pasta)
            imprime(pdf)
        atualiza(nome, {'status': 'impresso', 'impressoEm': agora(), 'erro': ''})
        log('  ✓ impresso')
    except Exception as e:
        atualiza(nome, {'status': 'erro', 'erro': str(e)[:200]})
        log('  ✗ erro:', e)

def limpeza():
    limite = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    for nome, d in consulta([('fila', 'escritorio')], 200):
        if d.get('status') in ('impresso', 'erro') and (d.get('criado') or '') < limite:
            try: apaga(nome)
            except Exception as e: log('não apagou', nome, e)

def sinal():
    ok, info = impressora_ok()
    atualiza('days/imp_status', {'visto': agora(), 'impressora': 'EPSON L395' if ok else 'impressora com problema: ' + info, 'versao': VERSAO})

def ciclo_unico():
    for nome, d in consulta([('fila', 'escritorio'), ('status', 'pendente')], 5):
        processa(nome, d)

def main():
    if '--teste' in sys.argv:
        S.get(); sinal(); print('OK: conectou no Firebase e avisou o app que a caixinha está online.'); return
    if '--uma-vez' in sys.argv:
        ciclo_unico(); return
    log('Impressora do escritório v' + VERSAO + ' começando. Impressora:', IMPRESSORA)
    ult_sinal = 0; ult_limpeza = 0; erros = 0
    while True:
        try:
            if time.time() - ult_sinal > 120: sinal(); ult_sinal = time.time()
            ciclo_unico()
            if time.time() - ult_limpeza > 3600: limpeza(); ult_limpeza = time.time()
            erros = 0
        except Exception as e:
            erros += 1; log('Problema (vai tentar de novo):', e)
            if erros > 3: S.token = None
            time.sleep(min(300, INTERVALO * erros))
        time.sleep(INTERVALO)

if __name__ == '__main__':
    main()
