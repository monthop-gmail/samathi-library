#!/usr/bin/env bash
# git สำหรับเนื้อหา (repo private) ใช้ .git-content คู่กับ .git ของระบบ (repo public) ในโฟลเดอร์เดียวกัน
#
#   tools/content-git.sh                 # sync: add เนื้อหาทั้งหมด → commit → push (ถ้ามี remote)
#   tools/content-git.sh sync "ข้อความ"  # sync พร้อมข้อความ commit
#   tools/content-git.sh status|log|...  # คำสั่ง git อื่น ๆ กับ repo เนื้อหา
#   tools/content-git.sh clone URL       # เครื่องใหม่: ดึงเนื้อหาลงโฟลเดอร์นี้
#
# .gitignore ของระบบเป็นแบบ allowlist ที่กันเนื้อหาไว้ จึง add ด้วย -f และกำหนดไฟล์ด้วย pathspec ข้างล่างแทน
set -euo pipefail
cd "$(dirname "$0")/.."
G=(git --git-dir=.git-content --work-tree=.)
CONTENT=(articles luangpor faq source notes)
EXCLUDE=(':(exclude,glob)**/*.mp4' ':(exclude,glob)**/*.webm' ':(exclude,glob)**/*.wav' ':(exclude,glob)**/audio/**')

case "${1:-sync}" in
  clone)
    git clone -q --bare "${2:?ใส่ URL ของ repo เนื้อหา}" .git-content
    "${G[@]}" config core.bare false
    "${G[@]}" config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'
    "${G[@]}" config status.showUntrackedFiles no
    "${G[@]}" reset -q
    "${G[@]}" ls-tree -r -z --name-only HEAD | xargs -0 -r "${G[@]}" checkout --
    ;;
  sync)
    "${G[@]}" add -f -A -- "${CONTENT[@]}" "${EXCLUDE[@]}"
    if "${G[@]}" diff --cached --quiet; then
      echo "เนื้อหาไม่มีอะไรเปลี่ยน"
    else
      "${G[@]}" commit -q -m "${2:-อัปเดตเนื้อหา $(date +%F)}"
      "${G[@]}" log --oneline -1
    fi
    if "${G[@]}" remote get-url origin >/dev/null 2>&1; then "${G[@]}" push -q origin HEAD; else echo "(ยังไม่มี remote: commit ไว้ในเครื่อง)"; fi
    ;;
  *)
    "${G[@]}" "$@"
    ;;
esac
