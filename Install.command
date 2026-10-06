#!/usr/bin/env bash
# Double-click in Finder to install (or repair) the content factory. Safe to run again any time.
cd "$(dirname "$0")" || exit 1
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
pause() { echo; read -r -p "Press Enter to close this window… " _; }
clear
printf "\033[1mContent factory — installer\033[0m\n\nThis takes 30–90 minutes (mostly downloads). Keep the Mac plugged in and this window open.\n\n"

if ! command -v brew >/dev/null 2>&1; then
  echo "Step 1: installing Homebrew (Apple's free tool installer). It will ask for your Mac password —"
  echo "typing it shows nothing on screen, that's normal. Press Enter when it asks."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" || { echo "Homebrew install failed."; pause; exit 1; }
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
  grep -q "brew shellenv" "$HOME/.zprofile" 2>/dev/null || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
fi

ARGS=()
mkdir -p factory/state
ram=$(( $(sysctl -n hw.memsize) / 1073741824 ))
if [ "$ram" -ge 15 ]; then rec=3; elif [ "$ram" -ge 12 ]; then rec=2; else rec=1; fi
cat <<EOF

Which setup fits this Mac? (it has ${ram} GB of memory — option ${rec} is recommended)
  1) Lite      8 GB Macs  · AI pictures + stock photos/footage · ~12 GB download
  2) Standard  12 GB+     · + the best picture model + AI music  · ~30 GB download
  3) Max       16 GB+     · + moving AI video clips              · ~60 GB download (needs a free Hugging Face token)
EOF
read -r -p "Type 1, 2 or 3 and press Enter [${rec}]: " pick
case "${pick:-$rec}" in 1) TIER=lite ;; 2) TIER=standard ;; *) TIER=max ;; esac
ARGS+=(--tier "$TIER")
if [ "$TIER" = max ] && [ ! -s factory/state/hf.token ]; then
  cat <<'EOF'

The AI video model (LTX-2.5, makes moving AI clips) needs a free Hugging Face token:
  1. Sign up at https://huggingface.co
  2. Open https://huggingface.co/dgrauet/ltx-2.5-mlx-q4 and click "Agree and access repository"
  3. Open https://huggingface.co/settings/tokens → Create new token → type "Read" → Create → copy it (starts with hf_)
EOF
  read -r -p "Paste the token here (or just press Enter to install Standard instead): " tok
  if [ -n "$tok" ]; then printf '%s' "$tok" > factory/state/hf.token && chmod 600 factory/state/hf.token
  else ARGS=(--tier standard); echo "OK — installing Standard (no AI video clips; reels use stock footage + moving photos)."; fi
fi

./setup.sh "${ARGS[@]}"
rc=$?
if [ $rc -ne 0 ]; then
  printf "\n\033[31mSomething went wrong (see the red line above).\033[0m Fix it and double-click Install again — it continues where it stopped.\n"
  pause; exit $rc
fi

.venv/bin/python scripts/factory.py install-watchdog >/dev/null 2>&1
.venv/bin/python scripts/factory.py resume
sleep 2; open "http://127.0.0.1:8765"
printf "\n\033[32m✓ Installed and running.\033[0m The dashboard opened in your browser.\n"
echo "Next: get ideas — Dashboard → 💡 Ideas → 🤖 Get ideas from ChatGPT (or ask Copilot: \"set up the automations\")."
pause
