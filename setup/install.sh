#!/usr/bin/env bash
# One-time setup for the daily synopsis. Safe to run again: it only asks for what is missing.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
config_dir="$HOME/.config/podtrac-synopsis"
config="$config_dir/config.json"
venv="$here/.venv"
export PATH="$HOME/.local/bin:$PATH"

echo "== Packages"
need=()
for pair in git:git gh:gh curl:curl crontab:cron unzip:unzip; do
    command -v "${pair%%:*}" >/dev/null || need+=("${pair##*:}")
done
python3 -c 'import ensurepip' 2>/dev/null || need+=(python3-venv)
if ((${#need[@]})); then
    sudo=(); ((EUID == 0)) || sudo=(sudo)
    "${sudo[@]}" apt-get update -qq
    "${sudo[@]}" apt-get install -y -qq "${need[@]}"
fi

echo "== rclone"
# Ubuntu's own package is often too old for OneDrive, so use rclone's installer.
command -v rclone >/dev/null || {
    sudo=(); ((EUID == 0)) || sudo=(sudo)
    curl -fsSL https://rclone.org/install.sh | "${sudo[@]}" bash
}

echo "== Anthropic SDK"
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
"$venv/bin/pip" install -q --disable-pip-version-check -r "$here/requirements.txt"

echo "== ant CLI"
[ -x "$HOME/.local/bin/ant" ] ||
    curl -fsSL https://platform.claude.com/install/ant.sh |
        ANT_INSTALL_DIR="$HOME/.local/bin" ANT_NO_MODIFY_PATH=1 sh

echo "== GitHub"
gh auth status --hostname github.com >/dev/null 2>&1 ||
    gh auth login --hostname github.com --git-protocol https

if [ ! -s "$config" ]; then
    while :; do
        read -rp "Repository to push to (owner/name): " repo
        repo="${repo#https://github.com/}"; repo="${repo%/}"; repo="${repo%.git}"
        [ "$(gh api "repos/$repo" --jq .permissions.push 2>/dev/null)" = true ] && break
        echo "This GitHub account cannot push to '$repo'. Try again."
    done
    read -rp "Local folder for the transcripts and the synopsis [/podcasts]: " podcasts
    mkdir -p "$config_dir"
    REPO="$repo" PODCASTS="${podcasts:-/podcasts}" USER_JSON="$(gh api user)" \
        python3 - "$config" <<'PY'
import json, os, sys
user = json.loads(os.environ["USER_JSON"])
json.dump({
    "repo": os.environ["REPO"],
    "podcasts_dir": os.environ["PODCASTS"],
    "git_name": user["login"],
    "git_email": f"{user['id']}+{user['login']}@users.noreply.github.com",
}, open(sys.argv[1], "w"), indent=2)
PY
fi

if ! grep -q '"cloud"' "$config"; then
    read -rp "rclone remote whose top folder holds srt_today_YYYY-MM-DD [onedrive:]: " cloud
    cloud="${cloud:-onedrive:}"
    [[ "$cloud" == *:* ]] || cloud="$cloud:"
    CLOUD="$cloud" python3 - "$config" <<'PY'
import json, os, sys
config = json.load(open(sys.argv[1]))
config["cloud"] = os.environ["CLOUD"]
json.dump(config, open(sys.argv[1], "w"), indent=2)
PY
fi

podcasts="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["podcasts_dir"])' "$config")"
if [ ! -w "$podcasts" ]; then
    echo "$(id -un) cannot write to $podcasts, where the synopsis folder is created. Fix that and run this again."
    exit 1
fi

echo "== Cloud storage"
"$venv/bin/python" "$here/daily_synopsis.py" --cloud

echo "== Claude"
# The daily job does not see this shell's variables, so test without them.
check() { env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN "$venv/bin/python" "$here/daily_synopsis.py" --check; }
if ! check; then
    if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then ant auth login; else ant auth login --no-browser; fi
    check
fi

echo "== Daily schedule"
job="55 23 * * * PATH=/usr/local/bin:/usr/bin:/bin:/snap/bin nice -n 19 '$venv/bin/python' '$here/daily_synopsis.py' 2>&1 | logger -t podtrac-synopsis"
{ crontab -l 2>/dev/null | grep -v 'podtrac-synopsis$' || true; echo "$job"; } | crontab -

echo "Setup is finished. The synopsis runs every day at 11:55 PM server time ($(date +%Z))."
