# 微信图片本机临时缓存索引实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Automatically archive account-temp images whose content MD5 exactly matches an authorized archived image message, including messages opened long ago.

**Architecture:** Keep existing message-specific attachment lookup and decoders. Add a bounded account-temp index that recognizes image files by content signature, caches stable file hashes in the worker, and links matching assets only to messages currently covered by channel whitelists. Run it from the worker independently of new-message collection, with account-level serialization. Ordinary-image CDN access and UI automation remain outside this implementation.

**Tech Stack:** Python 3.11, SQLAlchemy, PostgreSQL, existing media decoder, pytest.

**Spec:** `docs/superpowers/specs/2026-12-06-wechat-archive-image-recovery-design.md`

## Global Constraints

- Scope filesystem discovery to the configured WeChat account's `temp` subtree.
- Do not associate images by filename, path proximity, or timestamp. Require the decoded image's content MD5 to match the message MD5.
- Apply the existing image byte and pixel limits. Do not follow symlinks or Windows reparse points.
- Link media only for messages in a currently authorized channel whitelist.
- Bound per-pass candidate and byte reads, and continue scanning on later worker passes.
- Never log raw media XML, URL tokens, image keys, private candidate paths, or image content.
- Do not issue ordinary-image network requests or simulate WeChat UI actions.

## Review Focus

- Inline preview creates no local file. Ensure the UI and state describe “not found in local sources” without claiming WeChat did not download it.
- Unrelated photos share the account temp tree. Ensure only exact content-MD5 matches for current whitelisted messages are persisted.
- A file can change while read. Recheck identity, size, and modification time before accepting its hash or decoded bytes.
- A bounded scan may stop before a candidate. Rotate scan progress so later passes eventually cover all discovered entries.
- Duplicate images can belong to multiple messages or channels. Match all authorized references and recheck authorization before each association.

## File Map

- Create `wechat_archive/archive/temp_media.py` for safe image candidate discovery, content indexing, and bounded process-local cache.
- Modify `wechat_archive/archive/media.py` to accept an indexed candidate, decode it through the existing decoder, verify message MD5, and reuse asset storage.
- Create `wechat_archive/worker/media_temp_scan.py` to select authorized unresolved messages, match indexed candidates, and serialize account scans.
- Modify `wechat_archive/worker/loop.py` to run one bounded temp-media scan pass independently of scheduled message collection.
- Modify `wechat_archive/api/schemas.py` and the message-media error copy in `wechat_archive/archive/media.py` only as needed to remove the unsupported “微信尚未下载” assertion.
- Create `tests/unit/test_temp_media.py` for traversal and file identity behavior.
- Extend `tests/archive/test_media_api.py` for worker matching, authorization, and persisted image behavior.
- Update `README-ARCHIVE.md` and `.env.example` only if new scan settings are introduced.

### Task 1: Build a safe, bounded temp-image index

**Files:** Create `wechat_archive/archive/temp_media.py`; create `tests/unit/test_temp_media.py`.

**Interfaces:** Provide `index_temp_images(root: Path, *, account_config: Path | None, wechat_root: Path, max_file_bytes: int, max_files: int, max_read_bytes: int, cursor: str | None = None) -> TempImageIndexResult`. Return candidates keyed by decoded image MD5, plus a resumable traversal cursor and completion flag. Candidates carry a path and a stable file signature for final verification. Decode only recognized direct raster or WeChat V4 image signatures.

- [ ] **Step 1: Add failing tests** for recursive discovery across `RWTemp`, `InputTemp`, nested and extensionless PNG/JPEG files, ignoring unrelated formats, oversized files, symlinks, junction-like entries, and read-budget cursor rotation.
- [ ] **Step 2: Run the focused test file** and verify the new tests fail for the missing index implementation.
- [ ] **Step 3: Implement bounded discovery** using file signatures rather than extensions, stream MD5 hashing, stable-file checks, and a process-local cache for unchanged files.
- [ ] **Step 4: Run the focused test file** and verify all indexing and budget tests pass.

### Task 2: Match temp images to messages and persist assets

**Files:** Modify `wechat_archive/archive/media.py`; extend `tests/unit/test_temp_media.py`.

**Interfaces:** Add `process_temp_image_candidate(db: Session, account: Account, message: Message, candidate: TempImageCandidate) -> dict[str, int]`. Decode via `decode_image`, require decoded image MD5 to equal `content_json.md5`, and persist through the existing `_save_decoded` path.

- [ ] **Step 1: Add failing tests** for a matching temp PNG with an unrelated filename, a wrong-MD5 file, changed-file detection, decoder output MD5 mismatch, and an existing thumbnail upgraded to an original.
- [ ] **Step 2: Run the focused tests** and confirm the candidate-processing cases fail.
- [ ] **Step 3: Implement the candidate path** without weakening existing attachment resolution or image validation.
- [ ] **Step 4: Run the focused tests** and verify matching files persist once while mismatches do not create associations.

### Task 3: Run account-temp recovery in the worker

**Files:** Create `wechat_archive/worker/media_temp_scan.py`; modify `wechat_archive/worker/loop.py`; extend `tests/archive/test_media_api.py`.

**Interfaces:** Add `scan_temp_media_once(db: Session, *, worker_id: str) -> int` to process one account-bounded pass. Select accounts with unresolved image messages in channel sources, query messages by candidate MD5 and current channel whitelist, and reuse Task 2 processing. Use an advisory lock keyed by account. Preserve cursor state within the live worker process and continue later when the work budget expires.

- [ ] **Step 1: Add failing integration tests** proving an account temp image is attached to the exact matching whitelisted message, duplicate references are linked idempotently, and another channel's unlisted message is not linked.
- [ ] **Step 2: Add a restart/budget test** showing a later pass reaches candidates beyond the first pass and does not mark the scan finished early.
- [ ] **Step 3: Run the focused archive tests** and confirm scanner tests fail before implementation.
- [ ] **Step 4: Implement one account-serialized scan pass** and call it from the worker polling loop without blocking scheduled run/backfill claiming.
- [ ] **Step 5: Run focused archive tests** and verify the status, whitelist, budget, and restart assertions.

### Task 4: Correct recovery messaging and verify regressions

**Files:** Modify `wechat_archive/archive/media.py`; update relevant frontend copy only if existing text still asserts WeChat has not downloaded the image; extend tests; update `README-ARCHIVE.md`.

- [ ] **Step 1: Add a regression test** for the recovery hint shown when no local candidate exists, requiring neutral wording that says the archiver has not found a matching local image.
- [ ] **Step 2: Update copy and documentation** to explain that the scanner captures files already materialized under the account temp tree. Inline preview that produces no local file remains unavailable to this scanner.
- [ ] **Step 3: Run Python unit and archive tests**, then run frontend typecheck, tests, and build if frontend copy changed.
- [ ] **Step 4: Run compileall and the full Python test suite** to verify the final integration.

## Execution Notes

Implement natively in the current workspace. Keep the user’s pre-existing uncommitted changes intact. Do not commit or push during implementation. Real CDN download remains gated until a supported ordinary-image endpoint and an authorized end-to-end sample are verified.
