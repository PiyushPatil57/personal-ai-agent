import asyncio
import hashlib
import json
import re
import sys
import uuid

from pydantic import Field

from app.core.models import StrictModel, ToolResult
from app.tools.registry import Tool
from app.tools.research import SearchArgs
from app.tools.jobs import JobQuery

SKILLS = ["aws", "azure", "gcp", "linux", "docker", "kubernetes", "terraform", "ansible", "python",
          "bash", "jenkins", "git", "github actions", "gitlab", "ci/cd", "prometheus", "grafana",
          "cloudformation", "helm", "sql", "networking", "argocd", "powershell", "sre", "devops"]


def skills(text):
    return sorted(skill for skill in SKILLS if re.search(r"(?<!\w)" + re.escape(skill) + r"(?!\w)", text, re.I))


def match(resume, description):
    present, required = set(skills(resume)), set(skills(description))
    common = sorted(present & required)
    return {"score": round(100 * len(common)/len(required)) if required else None,
            "matched_skills": common, "missing_skills": sorted(required-present),
            "method": "Equal-weight overlap of explicitly mentioned skills; not an ATS prediction",
            "experience": "Review dates and role requirements manually; no inferred experience",
            "salary": "Unknown unless explicitly listed", "notice_period_fit": "Not inferred"}


class ResumeArgs(StrictModel):
    filename: str = Field(max_length=121)


class MatchArgs(ResumeArgs):
    job_description: str = Field(min_length=1, max_length=20000)
    source_url: str = Field(default="", max_length=2000)


class JobSearch(StrictModel):
    query: str = Field(default="", max_length=300)
    limit: int = Field(default=5, ge=1, le=10)


class ContactArgs(StrictModel):
    url: str = Field(max_length=2000)


class ApplicationDraft(MatchArgs):
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    candidate_name: str = Field(min_length=1, max_length=120)


class FollowupArgs(StrictModel):
    job_key: str = Field(max_length=300)
    candidate_name: str = Field(max_length=120)


class ExportArgs(StrictModel):
    text: str = Field(max_length=40000)


class Career:
    def __init__(self, service):
        self.s = service

    async def resume(self, owner, filename):
        data = self.s.files.read(owner, filename)
        if not data.startswith(b"%PDF-"):
            raise ValueError("Original PDF required")
        path = self.s.files.path(owner, filename)
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.agents.pdf_worker", str(path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(15):
                output, _ = await proc.communicate()
        except BaseException:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise
        if proc.returncode != 0 or len(output) > 250000:
            raise ValueError("PDF extraction failed")
        parsed = json.loads(output)
        text = parsed["text"]
        if not text.strip():
            raise ValueError("No extractable text; scanned PDFs require a text-based resume")
        evidence = [line.strip() for line in text.splitlines() if re.search(r"\b(19|20)\d{2}\b", line)][:25]
        return {"filename": filename, "sha256": hashlib.sha256(data).hexdigest(), "text": text,
                "skills": skills(text), "dated_experience_evidence": evidence, "untrusted": True,
                "note": "Dates are quoted evidence, not calculated years of experience"}


def register_career(registry, service):
    career = Career(service)

    async def resume(ctx, args):
        return ToolResult(data=await career.resume(ctx.owner, args.filename), private=True)

    async def score(ctx, args):
        candidate = await career.resume(ctx.owner, args.filename)
        result = match(candidate["text"], args.job_description)
        result.update(source_url=args.source_url, meets_skill_threshold=result["score"] is not None and
                      result["score"] >= service.settings.job_min_match)
        return ToolResult(data=result, private=True)

    async def search(ctx, args):
        data = await service.research.jobs.aggregate(JobQuery(query=args.query, limit=args.limit),
            roles=service.settings.job_roles if not args.query else None,
            locations=service.settings.job_locations if not args.query else None)
        if not data["results"]:
            query = args.query or (" OR ".join(service.settings.job_roles[:3]) + " jobs " +
                                   " OR ".join(service.settings.job_locations[:3]))
            leads = await service.research.search(SearchArgs(query=query[:300] + " jobs" if len(query) < 295
                                                            else query[:300], limit=args.limit),
                                                 owner=ctx.owner, providers=[p for p in
                                                service.settings.search_provider_priority if p != "wikipedia"])
            data["failures"].extend(leads["failures"])
            data["results"] = [dict(r, company=None, role=None, location=None, experience=None,
                                    salary=None, application_url=None, status="unverified",
                                    verification="General search lead; employer posting not checked")
                               for r in leads["results"]]
        data["preferences"] = {"roles": service.settings.job_roles, "locations": service.settings.job_locations,
            "max_experience": service.settings.job_max_experience, "target_lpa": service.settings.job_salary_lpa,
            "notice_days": service.settings.job_notice_days}
        data["note"] = ("Employer API postings are active at checked_at only. Cached observations may be stale. "
                        "Remotive is delayed 24 hours and requires source links/attribution. "
                        "General search leads are unverified. With no query, configured roles/locations "
                        "are literal feed filters. Salary, experience and notice compatibility need review.")
        return ToolResult(data=data)

    async def contacts(ctx, args):
        page = await service.research.page(args.url)
        emails = sorted(set(re.findall(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", page["text"])))
        return ToolResult(data={"source_url": page["url"], "publicly_listed_emails": emails,
                                "note": "Public listing alone does not establish recruiter identity or consent"})

    async def draft(ctx, args):
        candidate = await career.resume(ctx.owner, args.filename)
        result = match(candidate["text"], args.job_description)
        if result["score"] is None or result["score"] < service.settings.job_min_match:
            raise ValueError("Below configured skill-match threshold or insufficient matching evidence")
        supported = ", ".join(result["matched_skills"])
        body = (f"Hello,\n\nI would like to apply for the {args.role} role at {args.company}. "
                f"My resume includes {supported}, which also appear in the role description. "
                "I have attached my original resume for your review.\n\n"
                f"My notice period is {service.settings.job_notice_days} days, negotiable. "
                f"My target compensation is INR {service.settings.job_salary_lpa} LPA.\n\n"
                f"Thank you for your consideration.\n{args.candidate_name}")
        return ToolResult(data={"subject": f"Application: {args.role} — {args.candidate_name}", "body": body,
            "resume_file": args.filename, "job_key": args.source_url or hashlib.sha256(args.job_description.encode()).hexdigest(),
            "match": result, "status": "prepared locally; not sent", "source_url": args.source_url}, private=True)

    async def followup(ctx, args):
        application = service.store.one("SELECT * FROM applications WHERE owner=? AND job_key=? AND status='sent'",
                                        (ctx.owner, args.job_key))
        if not application:
            raise ValueError("No verified sent application found")
        return ToolResult(data={"to": application["recipient"], "subject": "Following up on my application",
            "body": "Hello,\n\nI am following up on my application and would appreciate any update "
                    "on the next steps. Thank you for your time.\n\n" + args.candidate_name,
            "original_message_id": application["message_id"], "status": "prepared locally; not sent",
            "note": "Search Gmail for replies before sending. Use a distinct follow-up job_key to avoid duplicates."}, private=True)

    async def export(ctx, args):
        name = service.files.write(ctx.owner, "report-" + uuid.uuid4().hex + ".txt", args.text.encode())
        return ToolResult(data={"filename": name}, private=True)

    for name, description, schema, handler, private in [
        ("resume_read", "Extract original PDF resume skills and dated experience evidence locally.", ResumeArgs, resume, True),
        ("job_match", "Explain skill-overlap score against a supplied job description.", MatchArgs, score, True),
        ("job_search", "Search employer APIs and Remotive, then configured web providers. Check vacancy status; no applications sent.", JobSearch, search, False),
        ("public_contacts", "Extract only email addresses actually published on a permitted public page.", ContactArgs, contacts, False),
        ("application_prepare", "Prepare a tailored application using only skills evidenced in resume.", ApplicationDraft, draft, True),
        ("followup_prepare", "Prepare follow-up for an existing verified sent application.", FollowupArgs, followup, True),
        ("report_export", "Save report text as a new local file for authorized Drive upload.", ExportArgs, export, True),
    ]:
        registry.register(Tool(name, description, schema, handler, private=private,
                               approval=name in {"job_search", "public_contacts"}))
