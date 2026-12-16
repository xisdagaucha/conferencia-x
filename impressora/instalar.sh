#!/bin/bash
# Instala a "impressora do escritório" do Conferência X na caixinha (Raspberry).
# Uso:  curl -fsSL https://xisdagaucha.github.io/conferencia-x/impressora/instalar.sh -o instalar.sh && bash instalar.sh
set -e
URL="https://xisdagaucha.github.io/conferencia-x/impressora"
DIR="$HOME/impressora-escritorio"
FILA="EscritorioEpson"
echo
echo "=== Conferência X · impressora do escritório ==="
echo "Isso leva uns 10 a 20 minutos. Não desligue a caixinha."
echo

echo "[1/6] Instalando os programas (CUPS, driver Epson e Chromium)..."
sudo apt-get update -qq
sudo apt-get install -y -qq cups printer-driver-escpr python3 curl >/dev/null
if ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null; then
  sudo apt-get install -y -qq chromium >/dev/null 2>&1 || sudo apt-get install -y -qq chromium-browser >/dev/null 2>&1 || sudo apt-get install -y -qq wkhtmltopdf >/dev/null
fi
sudo usermod -aG lpadmin "$USER" || true
sudo systemctl enable --now cups >/dev/null 2>&1 || true

echo "[2/6] Baixando o programa da impressora..."
mkdir -p "$DIR"
curl -fsSL "$URL/impressora_escritorio.py" -o "$DIR/impressora_escritorio.py"

echo "[3/6] Configurando a Epson L395..."
read -r -p "Endereço IP da impressora [192.168.1.106]: " IP < /dev/tty
IP=${IP:-192.168.1.106}
if ! ping -c 1 -W 3 "$IP" >/dev/null 2>&1; then
  echo "  Atenção: a caixinha não achou a impressora em $IP."
  echo "  Confira se a caixinha está no mesmo Wi-Fi da impressora (XISDAGAUCHA_CLIENTES) e se a impressora está ligada."
fi
URI=$(lpinfo --include-schemes dnssd -v 2>/dev/null | grep -i "L395" | head -1 | awk '{print $2}')
OK=0
if [ -n "$URI" ] && sudo lpadmin -p "$FILA" -E -v "$URI" -m everywhere >/dev/null 2>&1; then OK=1; fi
if [ "$OK" = 0 ] && sudo lpadmin -p "$FILA" -E -v "ipp://$IP/ipp/print" -m everywhere >/dev/null 2>&1; then OK=1; fi
if [ "$OK" = 0 ]; then
  PPD=$(lpinfo -m 2>/dev/null | grep -i "L395" | head -1 | awk '{print $1}')
  [ -z "$PPD" ] && PPD=$(lpinfo -m 2>/dev/null | grep -i "escpr" | head -1 | awk '{print $1}')
  sudo lpadmin -p "$FILA" -E -v "lpd://$IP:515/PASSTHRU" -m "$PPD"
fi
sudo lpadmin -p "$FILA" -o media=A4 -o PageSize=A4 >/dev/null 2>&1 || true
sudo cupsenable "$FILA"; sudo cupsaccept "$FILA"
echo "  Impressora configurada: $FILA"

echo "[4/6] Conta do Firebase"
echo "  Use o mesmo e-mail e senha que você digitou nos tablets em \"Entrar no aparelho\"."
read -r -p "  E-mail: " EMAIL < /dev/tty
read -r -s -p "  Senha: " SENHA < /dev/tty; echo
EMAIL="$EMAIL" SENHA="$SENHA" FILA="$FILA" DIR="$DIR" python3 - <<'PY'
import json, os
cfg = {"apiKey": "AIzaSyAOuWX7V2TXzdSF8nGBybOnzJfcXld6eOg", "projectId": "conferencia-x",
       "email": os.environ["EMAIL"], "senha": os.environ["SENHA"], "impressora": os.environ["FILA"], "intervalo": 15}
p = os.path.join(os.environ["DIR"], "config.json")
json.dump(cfg, open(p, "w"), indent=1)
os.chmod(p, 0o600)
PY

echo "[5/6] Testando a conexão..."
if ! python3 "$DIR/impressora_escritorio.py" --teste; then
  echo "  Não conseguiu entrar no Firebase. Confira o e-mail e a senha e rode o instalador de novo."
  exit 1
fi

echo "[6/6] Deixando ligado sempre (inclusive quando a caixinha reinicia)..."
sudo tee /etc/systemd/system/impressora-escritorio.service >/dev/null <<SVC
[Unit]
Description=Conferencia X - impressora do escritorio
After=network-online.target cups.service
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 $DIR/impressora_escritorio.py
Restart=always
RestartSec=20

[Install]
WantedBy=multi-user.target
SVC
sudo systemctl daemon-reload
sudo systemctl enable --now impressora-escritorio >/dev/null
echo
echo "Pronto! A caixinha já está esperando as listas."
echo "No app (Gestora > Imprimir) toque em \"Imprimir página de teste\" para conferir."
echo "Para ver o que a caixinha está fazendo:  journalctl -u impressora-escritorio -f"
