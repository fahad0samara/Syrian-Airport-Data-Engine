# تطابق الـ workflows وتفعيلها — ✅ لا انحراف قائم (2026-12-23)

> **الحالة بتاريخ 2026-12-23 (بعد `6a9e107`، 20:45 UTC):** كل
> الـ workflows الخمسة المفعّلة في `.github/workflows/` تطابق نسخها
> المراجعة في `docs/workflows/` **حرفياً (byte-for-byte)**، بما فيها
> الأرشيف الشهري ومراقب الحداثة. انحراف الأرشيف الشهري السابق
> (نسخة 294 سطراً ببصمة `6020e9cc…` وُضعت 17:15 UTC) صُحّح في
> `ec9acdd` (17:46 UTC) فصارت النسخة الحية هي المراجعة نفسها
> (182 سطراً، sha256 `b40a8c43…`)، ومراقب الحداثة فُعّل في
> `6a9e107` «Create ingestion-watchdog.yml» (176 سطراً، sha256
> `db182b4b…` في الجهتين). القاعدة الدائمة: النسخة الحية يجب أن
> تطابق نسخة `docs/workflows/` حرفياً، واختبار
> `tests/test_workflow_parity.py` هو الحارس — يفشل عمداً عند أي
> انحراف، وفشله هو الإنذار، لا يُخفى ولا يُستثنى منه ملف. صلاحيات
> أدوات الوكلاء لا تسمح بدفع `.github/workflows/`، فأي تفعيل أو
> استبدال مستقبلي يحتاج Fahad من المتصفح. أول تشغيل مجدول للأرشيف
> الشهري: **2027-01-01 ‏02:23 UTC** (05:23 دمشق) وسيؤرشف
> `data-2026-12`؛ لا تُشغّله يدوياً في كانون الأول «للتجربة».

## جدول التطابق (2026-12-23)

| الملف | `.github/workflows/` (مفعّل) | `docs/workflows/` (مراجَع) | الحكم |
|---|---|---|---|
| `daily-refresh.yml` | sha256 `04b4357c…` | نفس البصمة | ✅ متطابقان حرفياً |
| `pages.yml` | sha256 `0da62d91…` | نفس البصمة | ✅ متطابقان حرفياً |
| `ci.yml` | sha256 `32491c0f…` | نفس البصمة (أُضيفت نسخة مرجعية) | ✅ متطابقان حرفياً |
| `monthly-archive.yml` | sha256 `b40a8c43…` (182 سطراً) | نفس البصمة | ✅ متطابقان حرفياً (صُحّح في `ec9acdd`) |
| `ingestion-watchdog.yml` | sha256 `db182b4b…` (176 سطراً) | نفس البصمة | ✅ متطابقان حرفياً (فُعّل في `6a9e107`) |

البصمات لقطة بتاريخه؛ المرجع الدائم هو اختبار التطابق الحرفي
(byte-for-byte) الذي يقارن المجلدين ملفاً ملفاً ويفشل عند أي انحراف
أو ملف زائد/ناقص في أي جهة.

## ما كان الخطأ في النسخة المفعّلة سابقاً؟ (سجل تاريخي — حُلّ)

النسخة الخاطئة (بين استبدال 2026-12-23 ‏17:15 UTC وتصحيح
`ec9acdd` ‏17:46 UTC) كانت workflow عاماً
اسمه `monthly-archive` بمدخلات `period/force/allow_shrink`، وليست
النسخة المراجعة (`Monthly data archive` بمدخل `month` فقط). حتى
ترويستها كانت تقول إنها محفوظة في `docs/` لأن التوكن بلا صلاحية
workflow، رغم أنها كانت في `.github/workflows/` نفسها.

1. **كانت ستفشل حتماً عند التشغيل:** تبحث عن `scripts/monthly_archive.py`
   أو `src/monthly_archive.py` وتخرج بـ `exit 1` إن غابا، ولا يوجد
   أيٌّ منهما في الريبو (ولا `validate_archive.py`). تشغيل
   2027-01-01 ‏02:23 UTC كان سيفشل، ولن يُنشأ Release `data-2026-12`،
   ولن يعمل تحقق `scripts/data_state.py verify` الذي تفرضه النسخة
   المراجعة.
2. **تصميم نشر خاطئ لو نجحت:** وظيفة publish تدفع
   `data/archive data/processed static/data` مباشرة إلى `master`؛
   المراجعة تنشئ GitHub Release من فرع `data/daily` ولا تدفع لأي
   فرع. لا `data/archive` في الريبو أصلاً.
3. **لا مدخل `month` يدوي** بمعنى النسخة المراجعة (شهر سابق فقط،
   الحالي/المستقبلي مرفوض) لإعادة أرشفة شهر سابق بعينه.

هذه النسخة الخاطئة لم تعد موجودة؛ التحذير القائم الآن أضيق:
**لا تُشغّل الأرشيف الشهري الصحيح يدوياً في كانون الأول
«للتجربة»** — سينشئ `data-2026-11` بمحتوى كانون الأول الحالي.

## ما النسخة الصحيحة (`docs/workflows/monthly-archive.yml`)؟

- تعمل **يوم 1 الساعة 02:23 UTC** (05:23 دمشق)، أي **قبل** الالتقاط
  اليومي 03:17 UTC، فالمحتوى هو آخر التقاط في الشهر السابق (مساء
  يومه الأخير) بلا بيانات من الشهر الجديد وبلا سباق مع دفع
  `data/daily`. (النسخة الموثقة السابقة كانت 04:23، أي بعد التقاط
  صباح يوم 1 — صُحّح ذلك هنا.)
- الوسم للشهر **السابق** `data-YYYY-MM`، وحسابه بطريقة لا تخطئ عند
  التشغيل اليدوي أيام 29–31 (`date -d 'last month'` يعطي الشهر نفسه
  مثلاً في 31 آذار).
- مدخل `month` اليدوي يقبل شهراً سابقاً فقط: الشهر الحالي أو
  المستقبلي **مرفوض** حتى لا يُحجز وسم قبل اكتمال شهره.
- التحقق قبل الحزم بـ `scripts/data_state.py verify`: بصمات
  manifest + سلامة SQLite/FK + قائمة سماح.
- إن وُجد الـ Release لا يُمسّ أبداً (idempotent)، وإن كان
  `run_date` الحالة خارج شهر الوسم (أرشفة يدوية متأخرة) يظهر تحذير
  صريح وملاحظات الـ Release تسجّل التاريخ الحقيقي.
- التوكن على مستوى الخطوات التي تحتاجه فقط، لا على مستوى الـ job.

## خطوات الاستبدال عند أي انحراف مستقبلي (Fahad، من المتصفح، دقيقتان)

1. نسخة `docs/workflows/monthly-archive.yml` الصحيحة موجودة على
   `master` أصلاً (دُمج فرع إصلاح التطابق)؛ المطلوب فقط نسخها
   حرفياً فوق النسخة الحية، لا تعديل أيٍّ منهما أثناء النسخ.
2. في GitHub افتح `.github/workflows/monthly-archive.yml` واضغط
   قلم التحرير (Edit).
3. حدّد كل المحتوى واحذفه، والصق النص الجاهز في نهاية هذه الوثيقة
   كاملاً (مطابق حرفياً لنسخة docs؛ اختبار آلي يحرس ذلك).
4. Commit مباشرة على `master`، مثلاً برسالة:
   `Activate reviewed monthly-archive workflow (previous-month tag, day 1)`
5. تحقق في تبويب Actions أن «Monthly data archive» يعرض مدخل
   `month` عند Run workflow — **ولا تُشغّله يدوياً في كانون الأول
   للتجربة**: التشغيل اليدوي الآن سينشئ `data-2026-11` بمحتوى
   كانون الأول الحالي. أول تشغيل حقيقي هو 2027-01-01 ‏02:23 UTC
   وسينشئ `data-2026-12`.
6. بعد الاستبدال يصبح `tests/test_workflow_parity.py` أخضر وCI
   أخضر؛ إن بقي أحمر فالنسخ ما زالت منحرفة.

### إن فات الموعد (سيناريو استرداد، لم يحدث)

- **لو فات 2027-01-01 ‏02:23 UTC قبل الاستبدال:** النسخة الخاطئة
  كانت ستفشل (السكربت غائب) ولن تنشئ أي وسم أو Release — لا شيء مضلّل
  يحتاج حذفاً، لكن لا أرشيف أيضاً. استبدل الـ workflow بالنص
  المراجَع ثم شغّل يدوياً مرة واحدة (الافتراضي هو الشهر السابق
  `2026-12`، أو `month=2026-12` صراحة) لإنشاء `data-2026-12`؛
  المحتوى سيشمل التقاطات أوائل كانون الثاني وسيظهر تحذير
  `run_date` — مقبول كاسترداد، وملاحظات الـ Release توثّق التاريخ
  الحقيقي.

## النص الصحيح الجاهز للنسخ

انسخ كل ما داخل كتلة `yaml` التالية حرفياً فوق محتوى
`.github/workflows/monthly-archive.yml`:

<!-- BEGIN COPY: monthly-archive.yml -->
```yaml
name: Monthly data archive

# Monthly archive of the accumulating `data/daily` state to a GitHub
# Release (runbook section 8/9). The daily series cannot be
# re-fetched (sources expose a current-day window), so this is the
# off-branch safety copy; Fahad also keeps a downloaded copy outside
# GitHub (see runbook).
#
# - Runs on the 1st at 02:23 UTC (05:23 Asia/Damascus), BEFORE the
#   03:17 UTC daily refresh, so the archived state is the previous
#   month's last capture (its final evening) with no new-month data
#   and no race with the daily push. It is tagged with the PREVIOUS
#   month: `data-YYYY-MM`. Manual dispatch archives the previous
#   month too, unless a `month` input (YYYY-MM) names an older tag
#   explicitly; the current or a future month is rejected, so a
#   mid-month manual run can never reserve a tag whose content is
#   not yet the full month. A late/manual archive packs the current
#   state under the requested tag and warns loudly if the state's
#   run_date falls outside that month (the release notes always
#   record the true run date).
# - Idempotent: if the release already exists it is left untouched
#   (never overwritten) and the run succeeds with a summary note.
# - The state is verified (manifest hashes + SQLite integrity/FK +
#   allowlist via scripts/data_state.py) before anything is packed.
# - Split privileges as in daily-refresh: this job holds no secret
#   and processes no external content; its only write permission is
#   contents (release creation), and the token is scoped to the
#   steps that need it. It never pushes to any branch and never
#   prunes `data/daily` (pruning stays a manual, documented
#   decision by Fahad).
#
# ACTIVATION: copy this file to .github/workflows/monthly-archive.yml
# on master via the browser (scheduled workflows run only from the
# default branch). tests/test_workflow_parity.py fails until the
# activated copy is byte-identical to this one; see
# docs/workflow-parity-and-activation.md for the current drift.

on:
  schedule:
    - cron: "23 2 1 * *"
  workflow_dispatch:
    inputs:
      month:
        description: "Archive tag month YYYY-MM (default: previous month; current/future rejected)"
        required: false
        type: string

permissions:
  contents: read

concurrency:
  group: monthly-data-archive
  cancel-in-progress: false

jobs:
  archive:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: write
    env:
      STATE_DIR: ${{ github.workspace }}/../data-state
    steps:
      # Code checkout only for scripts/data_state.py verification.
      - uses: actions/checkout@v4
        with:
          persist-credentials: false

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Resolve archive month and check for existing release
        id: target
        env:
          GH_TOKEN: ${{ github.token }}
          INPUT_MONTH: ${{ inputs.month }}
        run: |
          set -eu
          # Previous month via "first of this month minus one day":
          # `date -d 'last month'` is wrong on the 29th-31st (e.g.
          # 2027-03-31 -> 2027-03), which would tag the current
          # month on a manual dispatch.
          prev="$(date -u -d "$(date -u +%Y-%m-01) -1 day" +%Y-%m)"
          month="${INPUT_MONTH:-$prev}"
          case "$month" in
            [0-9][0-9][0-9][0-9]-[0-9][0-9]) ;;
            *) echo "::error::month must be YYYY-MM, got: $month"; exit 1 ;;
          esac
          case "${month#*-}" in
            0[1-9]|1[0-2]) ;;
            *) echo "::error::month part must be 01-12, got: $month"; exit 1 ;;
          esac
          if [ "$month" \> "$prev" ]; then
            echo "::error::month $month is the current or a future month (previous month is $prev); refusing to reserve its tag before the month is complete."
            exit 1
          fi
          echo "month=$month" >> "$GITHUB_OUTPUT"
          echo "tag=data-$month" >> "$GITHUB_OUTPUT"
          if gh release view "data-$month" --repo "${{ github.repository }}" >/dev/null 2>gh-error.txt; then
            echo "exists=true" >> "$GITHUB_OUTPUT"
            echo "Release data-$month already exists; leaving it untouched."
          elif grep -qiE 'release not found|HTTP 404|not found' gh-error.txt; then
            echo "exists=false" >> "$GITHUB_OUTPUT"
          else
            echo "::error::Could not check for existing release data-$month (not a plain not-found); refusing to guess:"
            cat gh-error.txt
            exit 1
          fi

      - name: Check out and verify accumulating state (data/daily)
        if: steps.target.outputs.exists == 'false'
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -eu
          remote="https://x-access-token:${GH_TOKEN}@github.com/${{ github.repository }}.git"
          git clone -q --depth 1 --branch data/daily "$remote" "$STATE_DIR"
          echo "data/daily head: $(git -C "$STATE_DIR" rev-parse HEAD)"
          python scripts/data_state.py verify \
            --state-dir "$STATE_DIR" --work-dir "$GITHUB_WORKSPACE"

      - name: Pack state archive with checksum
        if: steps.target.outputs.exists == 'false'
        id: pack
        run: |
          set -eu
          month="${{ steps.target.outputs.month }}"
          run_date="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("run_date") or "")' "$STATE_DIR/state/manifest.json")"
          case "$run_date" in
            "$month"-*) ;;
            *) echo "::warning::State run_date ($run_date) is outside archive month $month: this packs the current data/daily state under tag data-$month (late/manual archive). The release notes record the true run date." ;;
          esac
          archive="syrian-airport-state-$month.tar.gz"
          tar -czf "$archive" -C "$STATE_DIR" state
          sha256sum "$archive" > "$archive.sha256"
          cat "$archive.sha256"
          python - "$STATE_DIR/state/manifest.json" > release-notes.md <<'PY'
          import json, sys
          m = json.load(open(sys.argv[1], encoding="utf-8"))
          counts = m.get("record_counts", {})
          print("Monthly archive of the accumulating `data/daily` state")
          print("(operational DB + processed exports + rolling raw JSON")
          print("+ manifest with per-file SHA-256).")
          print()
          print(f"- State generated at: {m.get('generated_at')}")
          print(f"- State run date: {m.get('run_date')} (run {m.get('run_id')})")
          print(f"- Code SHA: {m.get('code_sha')}")
          for key in sorted(counts):
              print(f"- {key}: {counts[key]}")
          print()
          print("Verify after download: `sha256sum -c *.sha256`, then")
          print("extract and run `scripts/data_state.py verify`.")
          print("Restore procedure: docs/daily-ingestion-runbook.md section 8.")
          PY
          echo "archive=$archive" >> "$GITHUB_OUTPUT"
          ls -lh "$archive"

      - name: Create GitHub Release with the archive
        if: steps.target.outputs.exists == 'false'
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -eu
          gh release create "${{ steps.target.outputs.tag }}" \
            --repo "${{ github.repository }}" \
            --title "Data archive ${{ steps.target.outputs.month }}" \
            --notes-file release-notes.md \
            "${{ steps.pack.outputs.archive }}" \
            "${{ steps.pack.outputs.archive }}.sha256"

      - name: Summarize result
        if: always()
        run: |
          {
            echo "## Monthly data archive"
            echo ""
            echo "- Tag: \`data-${{ steps.target.outputs.month }}\`"
            echo "- Already existed (untouched): ${{ steps.target.outputs.exists }}"
            echo "- Reminder: download the release asset and keep a copy outside GitHub (runbook section 9)."
          } >> "$GITHUB_STEP_SUMMARY"
```
<!-- END COPY: monthly-archive.yml -->
