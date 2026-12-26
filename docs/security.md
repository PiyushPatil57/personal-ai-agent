# Security model and known limitations

This is a personal, single-process service. It is not a hardened multi-tenant SaaS
or a guarantee of autonomous correctness. Review its configuration and approvals
before enabling real integrations.

Implemented boundaries:

- Bearer authentication on every management endpoint; strong random token required.
- Telegram ID allowlisting, private-chat restriction and per-owner task/file/memory access.
- Typed tool arguments, no arbitrary execution, exact container allowlists, bounded files.
- AI instruction disclosure consent and separate private-result disclosure consent.
- Network-query approvals, public-IP checks on all DNS answers and each redirect,
  pinned destination IP with original TLS hostname verification; environment proxies disabled.
- Robots checks for webpage extraction, bounded response size/time, no bypass mechanisms.
- Durable exact-argument approvals, pre-dispatch write checkpoint and uncertain-outcome recovery.
- Step/time/token limits, request reservations, bounded queues and persistent emergency stop.
- Fernet-encrypted OAuth credentials using an external key; metadata-only audit events.
- Sensitive log redaction; external HTTP client logs suppressed; request/body limits.

Important limitations:

1. **Prompt injection and hallucination:** untrusted content is labelled as data,
   but prompts cannot guarantee model obedience. Security comes from permissions
   and validation. Review recipient, URL, file, event and text arguments. Summaries,
   job match relevance and natural-language schedules can be wrong. A model's final
   answer is not proof; inspect stored tool receipts. Research compares sources and
   term occurrences, not universal truth or source independence.
2. **Cost:** local quota counters do not control account billing. Configure free
   tiers and hard account-side limits. No paid model fallback is selected by this
   app, but a Groq/Gemini key may belong to a billable account. Search free credits
   can change; Brave is optional. No application can promise unlimited free usage.
3. **External delivery:** SENT confirms Gmail acceptance, not recipient delivery.
   Cancellation cannot undo an accepted send. Network errors after writes remain
   uncertain; inspect remote state. Notifications are best-effort, not a durable
   outbox with delivery guarantees. Telegram is not an end-to-end encrypted bot channel.
4. **Storage:** SQLite memories/history, uploaded files and reports are plaintext.
   Protect the data directory with OS ACLs/disk encryption. On Windows, OAuth file
   ACLs inherit from your directory; POSIX chmod does not configure NTFS. Avoid
   shared or cloud-synced production data. No automatic retention purge is included;
   memory deletion does not cascade into task/history/upload deletion.
5. **Scheduling:** one process, 15-second tick precision, coalesced missed runs,
   no overlapping unfinished schedule tasks. Pending approval blocks later runs.
   A crash during a tool call stops automatic replay even for reads. There is no
   distributed lock or cross-host failover. Fixed recurring monitoring can be
   explicitly authorized; other sensitive actions keep per-run approval unless a
   finite recipient-specific email grant applies.
6. **Documents:** text-based PDF extraction only. No OCR, macro execution or ZIP
   extraction. PDF parsing runs in a timed subprocess; POSIX adds CPU/address-space
   limits, but Windows has no per-child hard memory limit in this implementation.
   A malicious PDF may transiently exceed the idle memory target. Only use files
   from trusted owners; put the runtime in an OS sandbox for stronger containment.
7. **Search/jobs:** DDGS is opt-in and may be blocked; no challenge solving,
   rotating proxies, browser impersonation or automatic backend switching is used.
   Wikipedia is encyclopedia-only. Brave needs zero-spend account setup.
   Public job APIs and search APIs use DNS-pinned HTTP with redirects refused.
   Employer API publication is verified only at the reported check time; cached
   postings can close later. Remotive and search leads are not employer-verified.
   Job availability, salary, experience and notice compatibility need review.
   Skill scores use a documented finite vocabulary and equal-weight overlap;
   they are not ATS scores. Candidate name/company/role fields require review.
   No automatic job-board login, form application or recruiter identity inference.
8. **Networking:** public HTTP(S) standard ports only. Internal websites and
   private DNS/metadata addresses are intentionally unreachable. Terms cannot be
   interpreted automatically. TLS checks reject expired/untrusted certificates
   rather than bypass verification to inspect them. No browser automation is
   currently necessary; Playwright is not installed.
9. **Google:** optional scopes may be broad because of Google API constraints.
   The user selects them explicitly. Existing Drive files may need broader
   read-only scope or upload through Telegram/API. Drive file creation verifies
   size, not remote content digest. Calendar uses the primary calendar only.
10. **Resource target:** idle resource use is measured in the validation document,
    not guaranteed across platforms and connectors. No local model runs. Disk
    history grows until the operator applies a retention/backup policy.

Emergency stop persists in SQLite and prevents new tasks, provider calls and
scheduled dispatch. It cancels active execution; already-dispatched external
requests may still complete. Clear it only with authenticated `/stop` API or
Telegram `/resume`. No AI tool can alter it or create recurring grants.

The application does not provide audio/music generation or cryptanalysis tools.
Its capability set intentionally excludes unrestricted code, shell and SSH access.
