#!/usr/bin/env bash
# Nightly SQLite backup → private opengate-data git repository.
# Runs ON the VPS. Example crontab:
#   17 4 * * * /opt/ternbridge/app/deploy/backup-data.sh
set -euo pipefail

DATA_DIR="${DATA_DIR:-/opt/ternbridge/data}"
WORK="${BACKUP_DIR:-/opt/ternbridge-backup}"
LOG="${BACKUP_LOG:-/opt/ternbridge/backup.log}"
BACKUP_REPO="${BACKUP_REPO:-git@github.com:thewhoareyou/opengate-data.git}"

mkdir -p "$WORK"
cd "$WORK"
[ -d .git ] || git init -q
git remote get-url origin >/dev/null 2>&1 || git remote add origin "$BACKUP_REPO"

cat > .gitignore <<'IGN'
*.env
*.key
*.pem
opengate.db-wal
opengate.db-shm
IGN

if [ ! -f "$DATA_DIR/opengate.db" ]; then
    echo "$(date -u +%FT%TZ) backup: no database yet" >> "$LOG"
    exit 0
fi

# Snapshot through SQLite's backup API rather than copying a live database.
python3 - <<PY
import sqlite3
src = sqlite3.connect("$DATA_DIR/opengate.db")
dst = sqlite3.connect("$WORK/opengate.db")
src.backup(dst)
dst.close()
src.close()
PY

git add -A
if git diff --cached --quiet; then
    echo "$(date -u +%FT%TZ) backup: no changes" >> "$LOG"
    exit 0
fi
git -c user.name="ternbridge-backup" \
    -c user.email="backup@ternbridge.local" \
    commit -qm "opengate backup $(date -u +%Y-%m-%d)"
git push -q origin HEAD:main 2>>"$LOG" || git push -q origin HEAD:master 2>>"$LOG"
echo "$(date -u +%FT%TZ) backup: pushed $(git rev-parse --short HEAD)" >> "$LOG"
