#!/bin/sh
# Instala o Git Graph Visualizer no sistema (Linux, glibc).
# Rode como usuário normal para instalar em ~/.local,
# ou como root para instalar em /usr/local.
set -eu

APP=git-graph-visualizer
SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ ! -f "$SRC/pyproject.toml" ]; then
  echo "Erro: execute este script dentro da pasta do projeto." >&2
  exit 1
fi

if [ "$(id -u)" -eq 0 ]; then
  PREFIX=${PREFIX:-/usr/local}
  SHARE="$PREFIX/share"
else
  PREFIX=${PREFIX:-$HOME/.local}
  SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
fi
BIN="$PREFIX/bin"
INSTALL_DIR="$SHARE/$APP"

# 1. git é usado pela aplicação em tempo de execução
if ! command -v git >/dev/null 2>&1; then
  echo "git não encontrado. Instalando via gerenciador de pacotes..."
  SUDO=""
  if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo >/dev/null 2>&1; then
      SUDO=sudo
    else
      echo "Erro: instale o git manualmente (sudo não disponível)." >&2
      exit 1
    fi
  fi
  if command -v apt-get >/dev/null 2>&1; then
    $SUDO apt-get update -qq && $SUDO apt-get install -y -qq git
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y -q git
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y -q git
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -Sy --noconfirm --needed git
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper -n install git
  elif command -v apk >/dev/null 2>&1; then
    $SUDO apk add --quiet git
  elif command -v xbps-install >/dev/null 2>&1; then
    $SUDO xbps-install -Sy git
  elif command -v emerge >/dev/null 2>&1; then
    $SUDO emerge -q dev-vcs/git
  else
    echo "Erro: instale o git manualmente e rode este script de novo." >&2
    exit 1
  fi
fi

# 2. uv baixa o Python 3.15 e instala as dependências (não depende da distro)
if ! command -v uv >/dev/null 2>&1; then
  echo "Instalando uv..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- https://astral.sh/uv/install.sh | sh
  else
    echo "Erro: instale curl ou wget e rode este script de novo." >&2
    exit 1
  fi
  PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  export PATH
fi

# 3. Ambiente isolado com a aplicação
echo "Instalando $APP em $INSTALL_DIR..."
mkdir -p "$INSTALL_DIR" "$BIN"
uv venv --quiet --clear --python 3.15 "$INSTALL_DIR/venv"
uv pip install --quiet --python "$INSTALL_DIR/venv/bin/python" "$SRC"

# 4. Comando no PATH
cat > "$BIN/$APP" <<EOF
#!/bin/sh
exec "$INSTALL_DIR/venv/bin/$APP" "\$@"
EOF
chmod +x "$BIN/$APP"

# 5. Ícone (versão arredondada) e atalho no menu de aplicativos
APPS_DIR="$SHARE/applications"
ICONS_DIR="$SHARE/icons/hicolor/512x512/apps"
mkdir -p "$APPS_DIR" "$ICONS_DIR"
cp "$SRC/assets/icon.png" "$ICONS_DIR/$APP.png"
# Icon com caminho absoluto: por nome, o KIconLoader do KDE degrada
# "git-graph-visualizer" até "git" e exibe o logo do Git do tema ativo
# (ex.: kora) em vez do ícone do app instalado no hicolor.
cat > "$APPS_DIR/$APP.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Git Graph Visualizer
Comment=Visualizador de repositórios Git locais
Exec=$BIN/$APP
Icon=$ICONS_DIR/$APP.png
Terminal=false
Categories=Development;
EOF

# 6. Atualiza o cache de ícones: sem isso o ícone novo não aparece no menu
# de aplicativos (GNOME/KDE leem o cache, não só a pasta).
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$SHARE/icons/hicolor" >/dev/null 2>&1 || true
fi

case ":$PATH:" in
  *":$BIN:"*) ;;
  *)
    echo "Adicione $BIN ao PATH, por exemplo no ~/.bashrc:"
    echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
    ;;
esac

echo "Pronto. Execute: $APP"
