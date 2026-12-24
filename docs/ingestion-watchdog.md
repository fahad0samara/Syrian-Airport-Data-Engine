# مراقب حداثة الالتقاط (Ingestion watchdog) — سدّ نقطة عمى «لم يبدأ أصلاً»

> **الحالة: مفعَّل.** نُسخ المراقب يدوياً إلى
> `.github/workflows/ingestion-watchdog.yml` على `master` في
> `6a9e107`، ونسختا `.github/workflows/` و`docs/workflows/`
> متطابقتان بايتاً ببايت ويحرسهما `tests/test_workflow_parity.py`.
> خطوات التفعيل أدناه محفوظة كسجل تاريخي وللاسترداد إن حُذف
> الملف؛ أي تعديل مستقبلي على أي workflow يحتاج النسخ اليدوي
> نفسه من Fahad عبر واجهة GitHub (أدوات الوكلاء بلا صلاحية
> `workflows`) ثم تحديث نسخة `docs/workflows/` لتطابقها.

## المشكلة

تنبيه `daily-refresh.yml` الحالي (`report-failure` + وسم
`ingestion-alert`) يعيش **داخل** تشغيل الالتقاط نفسه: يعمل فقط إن
بدأ التشغيل وفشل. إن أخّرت GitHub حدث الجدولة أو أسقطته فلم يبدأ
التشغيل أصلاً، لا يوجد ما يُنبّه — غياب صامت. حدث هذا فعلاً:
التقاط مساء 2026-12-23 ‏15:17 UTC لم يُطلق أي تشغيل حتى 18:31 UTC
على الأقل، ورأس `data/daily` بقي عند `095fde0`
(2026-12-23T08:20:20Z)، ولا Issue تنبيه — لأن لا تشغيل فشل، بل لا
تشغيل أصلاً.

## الحل

Workflow مجدول ثانٍ مستقل وخفيف
(`docs/workflows/ingestion-watchdog.yml`) يفحص **رأس فرع
`data/daily`** بدل نتيجة أي تشغيل، بقاعدتين متكاملتين:

- الفحص كل ساعتين عند الدقيقة `:47` UTC (إزاحة عن التقاطي `:17`
  حتى لا يسبق فحصٌ دفعَ الحالة)، ويدوياً بـ `workflow_dispatch`.
- **قاعدة نافذة الالتقاط (الأساسية)**: الالتقاطان مستحقان
  03:17 و15:17 UTC ويدفعان الحالة بعد دقائق. بعد انقضاء مهلة
  **ساعة** من بداية النافذة، يجب أن يحمل الرأس دفعاً عند بداية
  النافذة أو بعدها، وإلا فذلك الالتقاط لم يصل ويُنذر — حتى لو
  كان الرأس حديثاً. سبب إضافتها حادث 2026-12-24: إنقاذ يدوي
  صباحي 10:32Z صفّر عمر الرأس، ثم أُسقط التقاط مساء 15:17Z،
  فعتبة العمر وحدها ما كانت لتنذر قبل ~00:32Z رغم فقدان
  التقاط كامل. الإنقاذ اليدوي قبل النافذة لا يغطي إسقاطها،
  والدفع داخل المهلة لا يُنذر كذباً؛ أول فحص بعد المهلة
  (04:47/16:47Z) يلتقط الفقدان في الصباح/المساء نفسه.
- **قاعدة العمر (احتياط)**: عتبة **14 ساعة** (فاصل 12 ساعة +
  ~ساعتين سماحاً لتأخر جدولة GitHub) تبقى شبكة أمان إن تأخرت
  النوافذ وجدولة المراقب معاً.
- عند تجاوز العتبة (أو تعذّر قراءة الفرع بعد 3 محاولات): يفتح
  Issue واحداً بوسم `ingestion-watchdog` فيه عمر الرأس وبصمته
  وخطوات التحقق/الإنقاذ. الفحوص اللاحقة أثناء استمرار القدم **لا
  تعلّق من جديد** (إزالة تكرار: Issue واحد، بلا إزعاج إشعارات كل
  ساعتين)؛ الـIssue المفتوح نفسه هو الإشارة. التشغيل نفسه يخرج
  أحمر (`exit 1`) فلا يُخفى الفشل.
- عند أول فحص يرى رأساً حديثاً: يُغلق الـIssue تلقائياً بتعليق
  تعافٍ (البصمة والعمر ووقت الفحص). فترة قدم جديدة لاحقاً تفتح
  Issue جديداً.
- الوسم مختلف عمداً عن `ingestion-alert`: ذاك يعني «بدأ تشغيل
  وفشل»، وهذا يعني «لم يصل التقاط حديث أصلاً». لا يغلق أحدهما
  الآخر.
- بلا أسرار (فقط `GITHUB_TOKEN` المدمج)، بلا checkout، بلا كود
  مشروع، وبلا أي كتابة بيانات: الصلاحيات `contents: read` +
  `issues: write` فقط. مجاني بالكامل ضمن Actions.

## خطوات التفعيل الدقيقة (Fahad، من المتصفح، دقيقتان)

شرط مسبق: دمج الـPR الذي أضاف هذه الوثيقة ونسخة `docs/` إلى
`master` أولاً، حتى يكون النص المنسوخ هو المراجَع على `master`.

1. افتح الريبو على GitHub وانتقل إلى فرع `master`.
2. **Add file ← Create new file**، واكتب اسم الملف كاملاً بالمسار:
   `.github/workflows/ingestion-watchdog.yml`
   (كتابة `/` تنشئ المجلدات تلقائياً.)
3. الصق النص الجاهز في نهاية هذه الوثيقة كاملاً حرفياً، بلا أي
   تعديل أثناء اللصق.
4. Commit مباشرة على `master`، مثلاً برسالة:
   `Activate ingestion watchdog (stale data/daily alert)`
5. تحقق في تبويب **Actions** أن «Ingestion watchdog (stale
   data/daily)» ظهر، وشغّله يدوياً مرة (**Run workflow**، العتبة
   الافتراضية 14): إن كان رأس `data/daily` حديثاً ينتهي أخضر بلا
   Issue؛ إن كان قديماً فعلاً سيفتح Issue الإنذار فوراً — هذا
   صحيح لا عطل.
6. (اختياري، اختبار الإنذار نفسه) شغّله يدوياً بعتبة `0`: سيفتح
   Issue بوسم `ingestion-watchdog` وينتهي أحمر. ثم شغّله مجدداً
   بالعتبة الافتراضية 14: يجب أن يُغلق الـIssue تلقائياً بتعليق
   تعافٍ. إن لم يُغلق، لا تعتمد عليه وأبلغ الفريق.
7. بعد النسخ يعود `tests/test_workflow_parity.py` وCI أخضرين؛ إن
   بقيا أحمرين فالنسختان منحرفتان (غالباً حرف سقط أثناء اللصق) —
   أعد اللصق من النص أدناه.

لا تُفعّله على فرع غير `master`: الـworkflows المجدولة تعمل فقط
من الفرع الافتراضي.

## حدود الحل (بصراحة)

- **المراقب نفسه جدولة GitHub**: خاضع للتأخر/الإسقاط ذاته. يضيّق
  نقطة العمى (يلزم سقوط جدولتين مستقلتين معاً ليصمت كل شيء،
  والفحص كل ساعتين يعطي فرصاً كثيرة) ولا يلغيها. مراقب خارج
  GitHub تماماً قرار منفصل لاحق إن أردته.
- **عمر الرأس وكيل حداثة فقط**: يثبت أن دفع حالة وصل، لا أن
  البيانات الملتقطة كاملة/صحيحة؛ جودة المحتوى مسؤولية فحوص
  الالتقاط والـmanifest القائمة. وبالمقابل، دفع يدوي غير التقاطي
  إلى `data/daily` قد يُسكت الإنذار مؤقتاً.
- **لا تعليقات متكررة أثناء القدم**: إن تجاهلتَ الـIssue الأول،
  لن يذكّرك المراقب كل ساعتين (بتصميم، ضد الإزعاج)؛ لكن كل فحص
  قادم ينتهي أحمر في Actions، وقد يصلك بريد فشل مجدول حسب
  إعدادات إشعاراتك.
- **المهلة والعتبة موازنة**: مهلة النافذة ساعة؛ تأخر جدولة
  GitHub أكثر منها يُنذر ولو وصل الالتقاط بعدها (يُغلق الـIssue
  تلقائياً عند وصوله). عتبة العمر 14 مبنية على فاصل 12 ساعة +
  ساعتين سماحاً. إن تغيّر موعدا الالتقاط وجب مراجعة القاعدتين
  معاً (النوافذ مدمجة في دالة `capture_window_status` داخل
  الـworkflow وتختبرها `tests/test_watchdog_capture_windows.py`).
- إن عُطّل الـworkflow يدوياً من تبويب Actions أو حُذف فرع
  `data/daily`، فالأول صامت (لا مراقب للمراقب) والثاني يُنذر
  كتعذّر قراءة.

## النص الجاهز للنسخ

انسخ كل ما داخل كتلة `yaml` التالية حرفياً إلى الملف الجديد
`.github/workflows/ingestion-watchdog.yml` (اختبار آلي يحرس تطابق
هذا النص مع `docs/workflows/ingestion-watchdog.yml`):

<!-- BEGIN COPY: ingestion-watchdog.yml -->
```yaml
name: Ingestion watchdog (stale data/daily)

# Watchdog for the blind spot in daily-refresh.yml: its
# `report-failure` job only runs inside a run that STARTED and
# failed. If GitHub delays or drops the scheduled event itself
# (as happened to the 2026-12-23 15:17 UTC evening capture, which
# never started), nothing alerts and the missed capture is silent.
#
# This separate scheduled workflow checks the `data/daily` branch
# head instead of any run's result, with two complementary rules:
# - Capture-window rule (primary): captures are due 03:17 and
#   15:17 UTC and push state minutes later. Once a window's 1h
#   grace deadline has passed, the head must carry a push at/after
#   that window's start; otherwise that capture never landed and
#   we alert -- even if the head is young. (Age alone was blind
#   here: on 2026-12-24 a manual morning rescue at 10:32 UTC reset
#   the head age, the 15:17 UTC evening capture was then dropped,
#   and a 14h age threshold would not have alerted before
#   ~00:32 UTC despite a whole capture being lost.)
# - Age rule (backstop): head older than 14h also alerts (12h
#   capture spacing + ~2h slack), covering e.g. both windows and
#   this watchdog's own schedule being delayed together.
# - Checks run every 2h at :47 (offset from the :17 captures), so
#   a missed window is caught at the first check after its grace
#   deadline (04:47 / 16:47 UTC), same morning/evening, in time
#   for a manual workflow_dispatch rescue capture.
#
# Alerting: one deduplicated open issue labelled
# `ingestion-watchdog` (distinct from `ingestion-alert`, which
# means "a run started and failed"; this one means "no fresh
# capture landed at all"). While stale, later checks do NOT
# comment again (no notification spam); the open issue is the
# signal. The first fresh check closes it with a recovery note.
# A stale check also exits 1 so the run is red in Actions -- the
# alert never masks the failure.
#
# Safety: no secrets (only the built-in GITHUB_TOKEN), no checkout,
# no project code, and no data writes. Permissions are contents:
# read (branch head) + issues: write (the alert issue) only.
#
# ACTIVATION: this docs/ copy does nothing by itself. Scheduled
# workflows only run from the default branch, so Fahad must copy
# this file byte-for-byte to .github/workflows/ingestion-watchdog.yml
# on master via the GitHub web UI (agent tooling cannot push
# .github/workflows/). See docs/ingestion-watchdog.md. Until then
# tests/test_workflow_parity.py fails on purpose -- that red test
# is the "not yet activated" alarm, not a bug to relax.
#
# LIMIT: this watchdog is itself a GitHub schedule, so it shares
# GitHub's delay/drop risk; it narrows the blind spot (two
# independent schedules must both be dropped) but cannot remove
# it. Head-commit age is also only a freshness proxy: it proves a
# state push landed, not that the captured data is complete.

on:
  schedule:
    - cron: "47 */2 * * *"
  workflow_dispatch:
    inputs:
      threshold_hours:
        description: "Staleness threshold in hours (14 = production; 0 forces a test alert)"
        type: number
        default: 14

permissions:
  contents: read
  issues: write

concurrency:
  group: ingestion-watchdog
  cancel-in-progress: false

jobs:
  watchdog:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    env:
      GH_TOKEN: ${{ github.token }}
      REPO: ${{ github.repository }}
      RUN_URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}
      # Empty on schedule events; the script defaults it to 14.
      # (Not `inputs.threshold_hours || 14`: that would also
      # swallow an explicit 0 used for activation testing.)
      THRESHOLD_HOURS: ${{ inputs.threshold_hours }}
    steps:
      - name: Check data/daily head age; alert once if stale, close on recovery
        run: |
          set -uo pipefail
          threshold_hours="${THRESHOLD_HOURS:-14}"
          if ! printf '%s' "$threshold_hours" | grep -Eq '^[0-9]+(\.[0-9]+)?$'; then
            echo "::error::threshold_hours must be a non-negative number, got: $threshold_hours"
            exit 2
          fi
          threshold_sec="$(awk -v h="$threshold_hours" 'BEGIN { printf "%d", h * 3600 }')"
          now_epoch="$(date -u +%s)"
          now_iso="$(date -u '+%Y-%m-%d %H:%M UTC')"

          # Read the data/daily head (sha + committer date), with
          # retries so a transient API hiccup is not an alert.
          head_tsv=""
          for attempt in 1 2 3; do
            if head_tsv="$(gh api "repos/$REPO/branches/data%2Fdaily" \
                --jq '[.commit.sha, .commit.commit.committer.date] | @tsv' 2>/dev/null)" \
                && [ -n "$head_tsv" ]; then
              break
            fi
            head_tsv=""
            sleep 5
          done

          stale=0
          head_sha="unknown"
          head_date="unknown"
          age_hours="unknown"
          if [ -z "$head_tsv" ]; then
            stale=1
            reason="Could not read the data/daily branch head via the GitHub API after 3 attempts (branch missing, renamed, or API failure)."
          else
            head_sha="$(printf '%s' "$head_tsv" | cut -f1)"
            head_date="$(printf '%s' "$head_tsv" | cut -f2)"
            head_epoch="$(date -u -d "$head_date" +%s)"
            age_sec=$((now_epoch - head_epoch))
            age_hours="$(awk -v s="$age_sec" 'BEGIN { printf "%.1f", s / 3600 }')"

            # BEGIN capture-window-check
            # capture_window_status NOW_EPOCH HEAD_EPOCH GRACE_SEC
            # Echoes "<missed 0|1> <window_epoch>": the most recent
            # capture window (daily 03:17 / 15:17 UTC) whose grace
            # deadline has passed is "missed" when no state push
            # landed at/after that window's start. A manual rescue
            # BEFORE the window therefore cannot mask a dropped
            # scheduled capture, and a push inside the grace period
            # never false-alerts. Extracted and unit-tested by
            # tests/test_watchdog_capture_windows.py; keep the
            # BEGIN/END markers.
            capture_window_status() {
              local now_e="$1" head_e="$2" grace_s="$3"
              local day_start offset window_e latest=0
              day_start=$(( now_e - (now_e % 86400) ))
              for offset in 11820 55020 -74580 -31380; do
                window_e=$(( day_start + offset ))
                if [ $(( window_e + grace_s )) -le "$now_e" ] \
                    && [ "$window_e" -gt "$latest" ]; then
                  latest=$window_e
                fi
              done
              if [ "$latest" -gt 0 ] && [ "$head_e" -lt "$latest" ]; then
                echo "1 $latest"
              else
                echo "0 $latest"
              fi
            }
            # END capture-window-check

            # 1h grace: captures push minutes after :17; GitHub
            # schedule delay beyond 1h is itself worth an alert
            # (the issue auto-closes if the capture then lands).
            read -r window_missed window_epoch \
              <<< "$(capture_window_status "$now_epoch" "$head_epoch" 3600)"
            window_iso="$(date -u -d "@$window_epoch" '+%Y-%m-%d %H:%M UTC')"
            if [ "$window_missed" -eq 1 ]; then
              stale=1
              reason="the $window_iso capture window (+1h grace) passed with no state push at/after it; head predates the window (age ${age_hours}h). That capture probably never started, or started and never pushed state. A manual rescue before the window does not cover it."
            elif [ "$age_sec" -gt "$threshold_sec" ]; then
              stale=1
              reason="data/daily head is ${age_hours}h old (threshold ${threshold_hours}h). Captures run 03:17 and 15:17 UTC, so a capture probably never started, or started and never pushed state."
            else
              reason="data/daily head is ${age_hours}h old (threshold ${threshold_hours}h) and covers the $window_iso capture window."
            fi
          fi
          echo "Head: $head_sha at $head_date; age ${age_hours}h; stale=$stale"
          echo "$reason"

          if ! existing="$(gh issue list --repo "$REPO" \
              --label ingestion-watchdog --state open --limit 1 \
              --json number --jq '.[0].number // empty')"; then
            echo "::error::Could not list ingestion-watchdog issues; alert state unknown."
            exit 1
          fi

          if [ "$stale" -eq 1 ]; then
            if [ -n "$existing" ]; then
              echo "Watchdog issue #$existing already open; not commenting again (deduplicated)."
            else
              gh label create ingestion-watchdog --repo "$REPO" \
                --color D93F0B \
                --description "data/daily stale: a capture may not have started" \
                --force
              body="Ingestion watchdog: no fresh capture has landed on \`data/daily\`.

          - Checked: $now_iso (run: $RUN_URL)
          - data/daily head: \`$head_sha\` at $head_date (age ${age_hours}h, threshold ${threshold_hours}h)
          - $reason

          This is the silent failure mode the daily-refresh alert cannot see: if the scheduled capture never starts, no run exists to report it. A missed day is a permanent data gap (sources expose only a current-day / rolling window).

          What to do:
          1. Open Actions -> \"Daily ingestion refresh\": is there a queued/failed run near 03:17 or 15:17 UTC, or nothing at all? Is the workflow disabled?
          2. If nothing ran, rescue the capture today with Run workflow (workflow_dispatch; leave force_aviationstack off to protect the free quota).
          3. This issue closes automatically on the first watchdog check that sees a fresh head; no need to close it by hand."
              gh issue create --repo "$REPO" \
                --title "[watchdog] data/daily stale - a capture may not have started" \
                --label ingestion-watchdog --body "$body"
              echo "Opened ingestion-watchdog alert issue."
            fi
            {
              echo "## ⚠️ data/daily is stale"
              echo ""
              echo "$reason Head \`$head_sha\` at $head_date."
            } >> "$GITHUB_STEP_SUMMARY"
            echo "::error::data/daily stale: $reason See the ingestion-watchdog issue."
            exit 1
          fi

          if [ -n "$existing" ]; then
            gh issue close "$existing" --repo "$REPO" \
              --comment "Recovered: data/daily head \`$head_sha\` at $head_date is ${age_hours}h old (threshold ${threshold_hours}h), checked $now_iso (run: $RUN_URL). Closing automatically; a new stale period will open a fresh issue."
            echo "Closed watchdog issue #$existing (recovered)."
          else
            echo "Fresh and no open watchdog issue; nothing to do."
          fi
          {
            echo "## ✅ data/daily is fresh"
            echo ""
            echo "$reason Head \`$head_sha\` at $head_date."
          } >> "$GITHUB_STEP_SUMMARY"
```
<!-- END COPY: ingestion-watchdog.yml -->
