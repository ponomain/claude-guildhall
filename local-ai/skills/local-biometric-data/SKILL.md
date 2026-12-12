---
name: local-biometric-data
description: Privacy, consent, and storage of biometric identifiers (voice embeddings for speaker recognition, face fingerprints, etc.) that an application saves locally across sessions. Use this whenever designing "remember the speaker/user across recordings," any embedding vector that identifies a specific person and is saved to disk, or questions about GDPR/consent for local applications with no server.
---

# Privacy of locally stored biometric data

## Scope of this skill

A voice/face embedding saved to disk for re-recognizing a person across
sessions is a biometric identifier, even if the application is entirely
local and sends nothing over the network. This is not about the security
of the storage itself against being breached (disk encryption, access
rights — that's `appsec-code-audit`), but about **what** may be stored,
**for how long**, and **with whose knowledge** — something that isn't
solved by technical means but by a design decision made before writing
any code.

## Why "local" doesn't remove the privacy question

Intuitively it seems: if the data never leaves the user's disk, privacy
isn't relevant — but that's technical security (anyone who physically
gets access to the file), not the only axis. A voice embedding differs
from, say, a transcript cache in that:

- It's not about the **content** of the recording (what was said), but
  about the **identity** of the speaker — it identifies a specific person
  regardless of what they said, in any future recording they end up in.
- It can describe people who are **not the user of the application** and
  never gave any consent — for example, a second call participant whose
  voice ended up in the recording and was saved as "Speaker resembling
  Speaker A" without their knowledge.
- In some jurisdictions (GDPR — Art. 9, biometric data for the purpose of
  unique identification is classified as special category data), such
  data requires a stricter legal basis for processing than ordinary
  personal data — this applies regardless of where the file physically
  lives, as long as data about a person from the EU is being processed in
  principle. Don't state a precise legal interpretation without a fresh
  check (the rules change) — but treat this as a real, not hypothetical,
  risk when designing.

---

## Design decisions that need to be made BEFORE writing code

### 1. Consent — whose, exactly?

The application user's consent ("I allow embeddings to be saved") does
not cover **other people** whose voice ended up in the recording. For a
call/interview transcription tool this is a realistic default scenario,
not an edge case. Options, from weak to strong:

| Approach | What it provides | Risk |
|---|---|---|
| Ask nothing, save all voices from the recording | Maximum convenience | Direct violation of the consent principle for people who aren't the app's user |
| Explicit "remember speakers in this recording" toggle (off by default) | The user knowingly enables the feature | Doesn't address consent of the **other** people in the recording — only "do I want the app to do this" |
| Toggle + explicit UI notice that data for **all** voices in the recording is saved, not just the user's | Transparency | The user must obtain participants' consent themselves — the app can only remind them of this via text |
| Identification only of manually confirmed profiles ("this is me" / "this is Speaker A, adding to my local database"), with no automatic saving of unnamed voices | Data enters the database only through an explicit action | Less "magic," but every save is a conscious act, not a side effect of transcription |

Default is **off**, opt-in, not opt-out — when in doubt about which
approach to implement first.

### 2. Retention — a storage period, not "forever by default"

- An embedding with no set retention period is a typical mistake: the
  "remember the speaker" feature doesn't require storing it forever,
  only for as long as the user uses the feature.
- Build in: (a) a user-visible list of saved speaker profiles with the
  ability to delete a specific one, (b) optionally — automatic expiry of
  a profile not used for N months.
- Deletion must be **real** (deleting the file/record from the local
  database), not a "soft" `deleted=true` flag, unless that's specifically
  needed for another feature — for biometrics, the default should lean
  toward irreversible deletion on request.

### 3. A clear boundary between "recognizing speakers within one recording" and "recognizing across recordings"

Diarization ("Speaker 1," "Speaker 2" within a single file) and persistent
identification (a speaker-identification feature: "this looks like Speaker A" in a
**new** recording based on a saved profile) are qualitatively different
risk levels:

- Diarization without saving — the embedding lives in process memory for
  the duration of processing a single file and is never written to disk.
  Ordinary transcriber risk level, requires no additional decisions.
- Persistent identification — the embedding outlives the process, is
  written to disk, and participates in future comparisons. Precisely this
  transition ("from memory to disk, from one session to a persistent
  database") is the point where every item in this skill applies.
  Technically this can be a single function (`pyannote/embedding`) —
  enabling persistence is an architectural decision, not an
  implementation detail.

### 4. Storage — local DB, access rights like any sensitive data

- Embedding profiles go in the standard user application directory (see
  the pattern from `local-ai-app-packaging`: `%LOCALAPPDATA%\<AppName>` on
  Windows), not in a shared/synced folder by default (cloud sync — the same
  risk an output-path validation in the app guards against; the same
  principle applies to the profile database).
- If the platform/a future version envisions syncing across the user's
  devices — that's a separate decision requiring separate consent, not a
  side effect of the folder happening to be under OneDrive/iCloud.

---

## Checklist before implementing "remember the speaker"

- [ ] The feature is off by default (opt-in), with an explicit UI toggle.
- [ ] The UI explicitly explains that voices of **all** participants in
      the recording are saved, not just the user's.
- [ ] There is a visible list of saved profiles + the ability to
      irreversibly delete a specific profile.
- [ ] Profiles don't live "forever by default" without a conscious
      decision — at minimum a documented retention period or a manual
      review point.
- [ ] Data lives in a private user directory, not one synced by default.
- [ ] The README/UI explicitly states that this is biometric data and
      that responsibility for obtaining participants' consent lies with
      the application's user, if the recording isn't only of their own
      voice.

---

## What NOT to do

- Don't enable persistent speaker identification by default — opt-in
  only.
- Don't confuse the application user's consent with the consent of every
  voice in the recording — these are different people with different
  rights over their own data.
- Don't design storage "with no expiration date" as the only option — at
  minimum give the user manual deletion.
- Don't state an exact GDPR/local-law formulation without a fresh check
  (WebSearch) — this area changes; mark as [VERIFY] if the user needs an
  exact legal citation rather than a general principle.

## Further reading

- File/secret storage on disk in general (access rights, encryption) →
  `appsec-code-audit`.
- Where to put application user data per OS conventions →
  `local-ai-app-packaging`.
