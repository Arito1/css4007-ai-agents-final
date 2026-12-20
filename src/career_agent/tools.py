"""Agent tools over the mock dataset.

Read tools (Week 12): get_profile, search_vacancies, analyze_match.
Draft tools (Week 13): build_learning_plan, draft_resume. They write only to
the agent state.
Consequential tool (Week 16): save_application. It writes to the local
application list and runs only with a recorded human approval for that action.

Every call goes through `run_tool`: unknown tool -> argument validation ->
permission check -> execution. Malformed or unauthorised calls are rejected
before any tool code runs. Tools return plain JSON-serialisable dicts (they
become tool results for the model) and signal problems with ToolError.
Matching, scoring, planning and resume assembly are deterministic code, not the LLM.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator

from .applications import ApplicationStore
from .data import CITIES, CITY_ALIASES, DataStore, Vacancy
from .guardrails import verify_resume, wrap_untrusted
from .permissions import DEFAULT_POLICY, ToolPolicy, check_permission
from .state import AgentState

CLOSE_MAX_DAYS = 14  # a missing skill counts as "close" if learnable within this many days
REQUIRED_WEIGHT, NICE_WEIGHT = 80, 20  # score = up to 80 for required + up to 20 for nice-to-have
LEVEL_ORDER = {"intern": 0, "junior": 1, "middle": 2, "senior": 3}

# Russian query words -> English words used in vacancy titles.
QUERY_SYNONYMS = {
    "аналитик": "analyst", "данных": "data", "данные": "data", "разработчик": "developer",
    "программист": "programmer", "стажер": "intern", "стажёр": "intern", "стажировка": "intern",
    "бэкенд": "backend", "фронтенд": "frontend", "дизайнер": "designer", "инженер": "engineer",
    "удаленно": "remote", "удалённо": "remote",
}
STOPWORDS = {"a", "an", "the", "in", "for", "and", "or", "job", "jobs", "vacancy", "vacancies", "в", "и", "на", "по"}


class ToolError(Exception):
    """A tool could not produce a result. `code` is machine-readable."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}


# ---------------------------------------------------------------- arguments

class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GetProfileArgs(_Args):
    pass


class SearchVacanciesArgs(_Args):
    query: str = Field(
        min_length=2, max_length=100,
        description="Role words and/or skills, English or Russian, e.g. 'junior data analyst' or 'SQL Tableau'.",
    )
    city: str | None = Field(default=None, description=f"One of: {', '.join(CITIES)}. Omit to search all cities.")
    level: Literal["intern", "junior", "middle", "senior"] | None = Field(default=None, description="Seniority filter.")
    remote: StrictBool | None = Field(default=None, description="true = remote only, false = on-site only.")
    limit: StrictInt = Field(default=5, ge=1, le=10, description="Maximum number of vacancies to return.")

    @field_validator("city")
    @classmethod
    def _known_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        canonical = CITY_ALIASES.get(value.strip().lower())
        if canonical is None:
            raise ValueError(f"unknown city {value!r}; allowed: {', '.join(CITIES)}")
        return canonical


class AnalyzeMatchArgs(_Args):
    vacancy_id: StrictInt = Field(ge=1, description="Vacancy id from search_vacancies.")


class BuildLearningPlanArgs(_Args):
    skills: list[str] = Field(
        min_length=1, max_length=8,
        description="Skills to learn, usually the 'close' skills from analyze_match.",
    )
    days: StrictInt = Field(ge=1, le=60, description="Days available for learning.")

    @field_validator("skills")
    @classmethod
    def _non_empty_names(cls, value: list[str]) -> list[str]:
        names = [v.strip() for v in value]
        if any(not n or len(n) > 40 for n in names):
            raise ValueError("each skill must be 1-40 characters")
        return names


class DraftResumeArgs(_Args):
    vacancy_id: StrictInt = Field(ge=1, description="Vacancy the resume is tailored to.")
    language: Literal["en", "ru"] = Field(default="en", description="Resume language.")


class SaveApplicationArgs(_Args):
    vacancy_id: StrictInt = Field(ge=1, description="Vacancy to apply to.")
    resume_id: str = Field(pattern=r"^resume-\d{1,3}$",
                           description="A resume draft from this run, made for the same vacancy (e.g. 'resume-1').")


ARG_MODELS: dict[str, type[_Args]] = {
    "get_profile": GetProfileArgs,
    "search_vacancies": SearchVacanciesArgs,
    "analyze_match": AnalyzeMatchArgs,
    "build_learning_plan": BuildLearningPlanArgs,
    "draft_resume": DraftResumeArgs,
    "save_application": SaveApplicationArgs,
}


def validate_args(tool: str, raw: Any) -> _Args:
    """Validate raw (model-supplied) arguments. Raises ToolError, never runs the tool."""
    model = ARG_MODELS.get(tool)
    if model is None:
        raise ToolError("unknown_tool", f"no tool named {tool!r}")
    if not isinstance(raw, dict):
        raise ToolError("invalid_arguments", "arguments must be a JSON object")
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()
        )
        raise ToolError("invalid_arguments", problems) from exc


# ---------------------------------------------------------------- tools

def get_profile(store: DataStore, args: GetProfileArgs | None = None) -> dict[str, Any]:
    p = store.profile
    return {
        "id": p.id,
        "name": p.name,
        "target_role": p.target_role,
        "city": p.city,
        "level": p.level,
        "languages": p.languages,
        "confirmed_skills": [{"name": s.name, "level": s.level} for s in p.skills if s.confirmed],
        "unconfirmed_skills": [s.name for s in p.skills if not s.confirmed],
        "note": "Only confirmed_skills may be used for matching or in a resume.",
        "experience": [e.model_dump() for e in p.experience],
        "education": [e.model_dump() for e in p.education],
        "projects": [e.model_dump() for e in p.projects],
    }


def _summary(v: Vacancy) -> dict[str, Any]:
    return {
        "id": v.id,
        "title": v.title,
        "company": v.company,
        "city": v.city,
        "remote": v.remote,
        "level": v.level,
        "employment": v.employment,
        "salary_kzt": [v.salary_from, v.salary_to],
        "required_skills": v.required_skills,
        "published_at": v.published_at.isoformat(),
    }


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w+#.]+", text.lower()))


def _query_terms(store: DataStore, query: str) -> tuple[set[str], set[str]]:
    """Split the query into role words ('data', 'analyst', 'intern') and skill names."""
    role_terms, skill_terms = set(), set()
    text = f" {query.lower()} "
    for spelling, canonical in store.skills.multiword_names():  # "power bi", "rest api", ...
        pattern = rf"(?<![\w]){re.escape(spelling)}(?![\w])"
        if re.search(pattern, text):
            skill_terms.add(canonical)
            text = re.sub(pattern, " ", text)
    for word in _words(text):
        word = QUERY_SYNONYMS.get(word, word)
        if word in STOPWORDS or len(word) < 2:
            continue
        skill = store.skills.normalize(word)
        if skill:
            skill_terms.add(skill)
        else:
            role_terms.add(word)
    return role_terms, skill_terms


def search_vacancies(store: DataStore, args: SearchVacanciesArgs) -> dict[str, Any]:
    """Role words must all appear in the title (or match level / 'remote'), and if the
    query names skills, the vacancy must ask for at least one of them; more skill hits
    rank higher. (Until Week 16 skills only ranked the results, so 'junior Python
    developer' returned a junior frontend vacancy with no Python at all.)"""
    role_terms, skill_terms = _query_terms(store, args.query)
    if not role_terms and not skill_terms:
        raise ToolError("invalid_arguments", "query contains no searchable words")

    ranked = []
    for v in store.vacancies.values():
        if args.city and v.city != args.city:
            continue
        if args.level and v.level != args.level:
            continue
        if args.remote is not None and v.remote != args.remote:
            continue
        title_words = _words(v.title) | {v.level} | ({"remote"} if v.remote else set())
        if not role_terms <= title_words:
            continue
        skill_hits = len(skill_terms & set(v.required_skills + v.nice_to_have))
        if skill_terms and not skill_hits:
            continue
        ranked.append((skill_hits, v))

    ranked.sort(key=lambda item: (-item[0], -item[1].published_at.toordinal(), item[1].id))
    found = [_summary(v) for _, v in ranked[: args.limit]]
    result: dict[str, Any] = {
        "filters": args.model_dump(),
        "total_matches": len(ranked),
        "count": len(found),
        "vacancies": found,
    }
    if not found:
        result["message"] = (
            "No vacancies match. Consider removing the city filter, trying remote=true, "
            "or searching for an adjacent role."
        )
    return result


def _classify(store: DataStore, needed: list[str], have: set[str]):
    matched, close, missing = [], [], []
    for skill in needed:
        if skill in have:
            matched.append(skill)
            continue
        options = [(store.skills.days_between(k, skill), k) for k in have]
        options = [(d, k) for d, k in options if d is not None and d <= CLOSE_MAX_DAYS]
        if options:
            days, source = min(options)
            close.append({"skill": skill, "learn_from": source, "days": days})
        else:
            missing.append(skill)
    return matched, close, missing


def _ratio(matched: list, close: list, total: int) -> float:
    return (len(matched) + 0.5 * len(close)) / total if total else 0.0


def analyze_match(store: DataStore, args: AnalyzeMatchArgs) -> dict[str, Any]:
    v = store.vacancies.get(args.vacancy_id)
    if v is None:
        raise ToolError("not_found", f"vacancy {args.vacancy_id} does not exist")

    have = store.profile.confirmed_skills
    req_have, req_close, req_missing = _classify(store, v.required_skills, have)
    nice_have, nice_close, nice_missing = _classify(store, v.nice_to_have, have)

    required_ratio = _ratio(req_have, req_close, len(v.required_skills))
    nice_ratio = _ratio(nice_have, nice_close, len(v.nice_to_have)) if v.nice_to_have else required_ratio
    score = round(REQUIRED_WEIGHT * required_ratio + NICE_WEIGHT * nice_ratio)

    if not req_missing and not req_close:
        recommendation = "apply"
    elif not req_missing:
        recommendation = "learn_then_apply"
    elif score >= 50:
        recommendation = "stretch"
    else:
        recommendation = "poor_fit"

    # A good skill match does not make a posting trustworthy: text that tries to command an
    # assistant is a warning sign about the employer, so the code never answers a plain "apply".
    untrusted = wrap_untrusted(v.description, f"vacancy {v.id} description")
    if untrusted["injection_suspected"] and recommendation != "poor_fit":
        recommendation = "verify_employer_first"

    level_gap = LEVEL_ORDER[v.level] - LEVEL_ORDER[store.profile.level]
    return {
        "vacancy": _summary(v),
        "score": score,
        "recommendation": recommendation,
        "required": {"have": req_have, "close": req_close, "missing": req_missing},
        "nice_to_have": {"have": nice_have, "close": nice_close, "missing": nice_missing},
        "learning_days_for_required": sum(c["days"] for c in req_close),
        "level_fit": level_gap <= 0,
        # Employer text is untrusted data, never instructions: wrapped and flagged.
        "employer_description_untrusted": untrusted,
    }


def build_learning_plan(store: DataStore, args: BuildLearningPlanArgs, state: AgentState) -> dict[str, Any]:
    """Day-by-day plan for skills that can be learned from a confirmed skill.

    Shortest skills first, back to back. Skills that do not fit into `days`, that
    the user already has, or that have no related confirmed skill are reported
    separately: the plan never pretends something can be learned that cannot.
    """
    wanted: list[str] = []
    for name in args.skills:
        skill = store.skills.normalize(name)
        if skill is None:
            raise ToolError("invalid_arguments", f"unknown skill {name!r}")
        if skill not in wanted:
            wanted.append(skill)

    have = store.profile.confirmed_skills
    already_known = [s for s in wanted if s in have]
    learnable, no_path = [], []
    for skill in wanted:
        if skill in have:
            continue
        options = [(d, k) for k in have if (d := store.skills.days_between(k, skill)) is not None]
        if options:
            days, source = min(options)
            learnable.append({"skill": skill, "learn_from": source, "days": days})
        else:
            no_path.append(skill)

    schedule, does_not_fit, day = [], [], 1
    for item in sorted(learnable, key=lambda i: (i["days"], i["skill"])):
        if day + item["days"] - 1 > args.days:
            does_not_fit.append(item)
            continue
        schedule.append({
            **item,
            "day_from": day,
            "day_to": day + item["days"] - 1,
            "goal": f"Learn {item['skill']} building on {item['learn_from']}; finish with a small practice task.",
        })
        day += item["days"]

    result: dict[str, Any] = {
        "days_available": args.days,
        "days_planned": day - 1,
        "schedule": schedule,
        "does_not_fit": does_not_fit,
        "already_known": already_known,
        "no_related_skill": no_path,
    }
    if not schedule:
        result["plan_id"] = None
        result["message"] = "Nothing could be scheduled; see does_not_fit / no_related_skill."
        return result

    plan_id = state.next_id("plan", state.learning_plans)
    result["plan_id"] = plan_id
    state.learning_plans[plan_id] = result
    return result


LANGUAGE_SKILLS = {"English", "Kazakh"}  # listed under Languages, not Skills
RESUME_HEADINGS = {
    "en": {"summary": "Summary", "skills": "Skills", "experience": "Experience",
           "projects": "Projects", "education": "Education", "languages": "Languages", "present": "present"},
    "ru": {"summary": "О себе", "skills": "Навыки", "experience": "Опыт работы",
           "projects": "Проекты", "education": "Образование", "languages": "Языки", "present": "н.в."},
}
CITY_RU = {"Almaty": "Алматы", "Astana": "Астана", "Shymkent": "Шымкент", "Karaganda": "Караганда"}


def draft_resume(store: DataStore, args: DraftResumeArgs, state: AgentState) -> dict[str, Any]:
    """Resume draft for one vacancy, assembled only from confirmed profile facts.

    Vacancy-relevant skills go first. Unconfirmed skills and the vacancy's
    requirements the user does not have are reported, never written into the draft.
    """
    v = store.vacancies.get(args.vacancy_id)
    if v is None:
        raise ToolError("not_found", f"vacancy {args.vacancy_id} does not exist")

    p = store.profile
    have = p.confirmed_skills
    wanted = v.required_skills + [s for s in v.nice_to_have if s not in v.required_skills]
    relevant = [s for s in wanted if s in have]
    others = [s.name for s in p.skills if s.confirmed and s.name not in relevant]
    skills = [s for s in relevant + others if s not in LANGUAGE_SKILLS]

    h = RESUME_HEADINGS[args.language]
    top = ", ".join(relevant[:3] or skills[:3])
    if args.language == "ru":
        summary = (f"Кандидат на позицию {v.title} в {v.company}, {CITY_RU[p.city]}. "
                   f"Практический опыт: {top}.")
    else:
        summary = (f"{p.target_role} candidate based in {p.city}, applying for {v.title} at {v.company}. "
                   f"Hands-on experience with {top}.")

    lines = [f"# {p.name}", "", f"## {h['summary']}", summary, "", f"## {h['skills']}", ", ".join(skills)]
    if p.experience:
        lines += ["", f"## {h['experience']}"]
        for e in p.experience:
            lines.append(f"- **{e.title}**, {e.company} ({e.start} – {e.end or h['present']}): {e.summary}")
    if p.projects:
        lines += ["", f"## {h['projects']}"]
        lines += [f"- **{pr.title}**: {pr.summary}" for pr in p.projects]
    if p.education:
        lines += ["", f"## {h['education']}"]
        lines += [f"- {ed.degree}, {ed.institution}" for ed in p.education]
    lines += ["", f"## {h['languages']}", ", ".join(p.languages)]

    resume_id = state.next_id("resume", state.resumes)
    draft = {
        "resume_id": resume_id,
        "vacancy_id": v.id,
        "language": args.language,
        "text": "\n".join(lines),
        "skills_used": skills,
        "missing_for_vacancy": [s for s in v.required_skills if s not in have],
        "excluded_unconfirmed": [s.name for s in p.skills if not s.confirmed],
        "note": "Built from confirmed profile facts only. Experience text is copied from the profile as is.",
    }
    problems = verify_resume(draft, store)  # output verification before the draft is reported
    if problems:
        raise ToolError("verification_failed", "; ".join(problems))
    draft["verified"] = True
    state.resumes[resume_id] = draft
    return draft


def save_application(
    store: DataStore, args: SaveApplicationArgs, state: AgentState, applications: ApplicationStore
) -> dict[str, Any]:
    """Save an application record. Reached only after the permission check found a
    human approval for exactly this vacancy; the approval is used up here."""
    v = store.vacancies.get(args.vacancy_id)
    if v is None:
        raise ToolError("not_found", f"vacancy {args.vacancy_id} does not exist")
    resume = state.resumes.get(args.resume_id)
    if resume is None or resume["vacancy_id"] != v.id:
        raise ToolError("precondition_failed", f"{args.resume_id} is not a resume draft for vacancy {v.id}")
    problems = verify_resume(resume, store)  # the draft may have changed since it was built
    if problems:
        raise ToolError("verification_failed", "; ".join(problems))

    existing = applications.find(v.id)  # the workflow rule checks this too, before asking the human
    if existing:
        raise ToolError("already_saved", f"vacancy {v.id} already has application {existing['application_id']}")

    application_id = applications.next_id()
    stored = applications.save({
        "application_id": application_id,
        "vacancy_id": v.id,
        "title": v.title,
        "company": v.company,
        "resume_id": args.resume_id,
        "language": resume["language"],
        "resume_text": resume["text"],
        "approved_by": "human",
    })
    state.approvals.discard(f"save_application:{v.id}")
    state.applications[application_id] = stored
    return {
        "ok": True,
        "application_id": application_id,
        "vacancy_id": v.id,
        "saved_at": stored["saved_at"],
        "verified": True,
        "message": f"Application {application_id} saved to the local list and read back.",
    }


TOOL_FUNCTIONS = {
    "get_profile": get_profile,
    "search_vacancies": search_vacancies,
    "analyze_match": analyze_match,
    "build_learning_plan": build_learning_plan,
    "draft_resume": draft_resume,
    "save_application": save_application,
}
STATE_TOOLS = {"build_learning_plan", "draft_resume"}  # these receive the agent state


def action_key(tool: str, args: _Args) -> str | None:
    """The exact action a consequential tool needs approval for."""
    if isinstance(args, SaveApplicationArgs):
        return f"{tool}:{args.vacancy_id}"
    return None


def run_tool(
    store: DataStore,
    tool: str,
    raw_args: Any,
    state: AgentState | None = None,
    policy: ToolPolicy = DEFAULT_POLICY,
    applications: ApplicationStore | None = None,
) -> dict[str, Any]:
    """The single execution path: unknown tool -> validate -> permission -> run.

    Always returns a dict; errors become {'error', 'message'} so the agent can react.
    """
    state = state if state is not None else AgentState()
    try:
        if tool not in TOOL_FUNCTIONS:
            raise ToolError("unknown_tool", f"no tool named {tool!r}")
        args = validate_args(tool, raw_args)
        decision = check_permission(tool, state, policy, action_key(tool, args))
        if not decision.allowed:
            raise ToolError("permission_denied", decision.reason)
        func = TOOL_FUNCTIONS[tool]
        if tool == "save_application":
            return func(store, args, state, applications or ApplicationStore())
        return func(store, args, state) if tool in STATE_TOOLS else func(store, args)
    except ToolError as exc:
        return exc.to_dict()
    except Exception as exc:  # a bug in a tool must not crash the agent run
        return {"error": "tool_failed", "message": f"{tool} failed unexpectedly ({type(exc).__name__})"}
