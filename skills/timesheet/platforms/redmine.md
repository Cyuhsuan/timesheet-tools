# Platform: Redmine

Everything the `timesheet` flow needs that is specific to Redmine. Work items are Redmine
issues; the 票號 column holds the issue id.

Shared rules from the `redmine` skill apply: auth header `X-Redmine-API-Key: $REDMINE_API_KEY`,
`curl -sS --fail-with-body`, never echo or store the key, payloads go in the scratchpad.

## Preflight

```bash
test -n "${REDMINE_URL:-}" && test -n "${REDMINE_API_KEY:-}"
```

Missing → point at `<skill-dir>/../redmine/references/setup.md` and stop.

## Verify

Setup's connection check:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H "X-Redmine-API-Key: $REDMINE_API_KEY" "$REDMINE_URL/users/current.json"
```

| Result | Meaning |
| --- | --- |
| `200` | Working |
| `401` | Wrong key, or the REST web service is disabled |
| `000` | Cannot reach the host — URL, VPN or DNS |

Anything but `200` → explain with this table and point at
`<skill-dir>/../redmine/references/setup.md`.

## Activity list

Setup offers the site's own Activities:

```bash
curl -sS --fail-with-body -H "X-Redmine-API-Key: $REDMINE_API_KEY" \
  "$REDMINE_URL/enumerations/time_entry_activities.json"
```

Offer only entries with `active: true`. The `is_default` entry is a hint for `development`,
nothing more — the user picks each of the three.

## Status list

Setup offers the site's own statuses for the Status change:

```bash
curl -sS --fail-with-body -H "X-Redmine-API-Key: $REDMINE_API_KEY" \
  "$REDMINE_URL/issue_statuses.json"
```

Offer only entries with `is_closed: false`. Ids differ per site, so never assume them.

## Candidates

Fetch once per run:

```bash
curl -sS --fail-with-body -H "X-Redmine-API-Key: $REDMINE_API_KEY" \
  "$REDMINE_URL/issues.json?assigned_to_id=me&status_id=open&limit=100"
```

Each candidate's project is `project.name`; subject is `subject`.

## Work item details

Every issue in the Candidates response already carries what `rows.json`'s `tickets` needs:

| `tickets` field | Issue field |
| --- | --- |
| `subject` | `subject` |
| `estimate` | `estimated_hours` (absent or `null` → `null`) |
| `spent` | `spent_hours` — everyone's time entries on that issue, subtasks not included |
| `status`, `status_id` | `status.name`, `status.id` |
| `assigned_to_me` | `true` for an issue from the Candidates call; otherwise whether `assigned_to.id` equals the `user.id` of `GET /users/current.json` |

For an issue that was not in the Candidates response (mapped by an explicit reference, or
found by a wider search), read the same fields from `GET $REDMINE_URL/issues/<id>.json`.

## Explicit references

What counts as an explicit issue reference for the 明確票號 and 規格連結 rules:

- In a commit subject or branch name: `#12345`, `refs #12345`, `issues/12345`
- In a repo's `.scratch/<feature>/` spec or docs: a `Redmine: …/issues/<id>` line

## Already logged

```bash
curl -sS --fail-with-body -H "X-Redmine-API-Key: $REDMINE_API_KEY" \
  "$REDMINE_URL/time_entries.json?user_id=me&from=<since>&to=<until>&limit=100"
```

Sum `hours` per `spent_on` for `logged`; keep `issue.id` + `spent_on` pairs for the
"same issue+date already has a time entry" warning.

## Activities

The ids come from the user's config (`activities`), chosen in Setup from the Activity list.
Send the configured id as `activity_id`; never fall back to Redmine's own default activity.

## Submit

For each row write a payload to the scratchpad and post it:

```json
{"time_entry":{"issue_id":57379,"spent_on":"2026-10-01","hours":2.0,"activity_id":9,"comments":"<說明>"}}
```

```bash
curl -sS --fail-with-body -X POST -H "Content-Type: application/json" \
  -H "X-Redmine-API-Key: $REDMINE_API_KEY" -d @<payload.json> "$REDMINE_URL/time_entries.json"
```

`201` with the created entry is success. Report per row: issue link `$REDMINE_URL/issues/<id>`,
hours, and the returned time entry id. To check whether an entry exists before re-sending, use
the Already logged call.

## Change status

For each issue the flow says to move, write the payload to the scratchpad and send it, with
`status_to.id` as the status:

```json
{"issue":{"status_id":7}}
```

```bash
curl -sS --fail-with-body -X PUT -H "Content-Type: application/json" \
  -H "X-Redmine-API-Key: $REDMINE_API_KEY" -d @<payload.json> "$REDMINE_URL/issues/<id>.json"
```

`204` is success. Send nothing but `status_id` — no note, no other field. `422` means the
site's workflow does not allow that move for this account, `403` that the account may not edit
the issue; report the body and go on to the next issue.
