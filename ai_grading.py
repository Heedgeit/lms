from groq import Groq
import json
from config import GROQ_API_KEY


def _get_client() -> Groq:
    """Return a Groq client, raising a clear error if the key is missing."""
    if not GROQ_API_KEY:
        raise EnvironmentError(
            "GROQ_API_KEY is not configured. Please add it to your "
            "environment variables or .env file and restart the app."
        )
    return Groq(api_key=GROQ_API_KEY)


def grade_submission(text: str, rubric: list) -> dict:
    """
    Grade a submission against a rubric.

    The prompt enforces a STRICT output schema. Every breakdown entry must use
    the key  awarded_marks  (a number) — no ambiguity, no guessing downstream.
    """
    # Graceful error if key is absent
    try:
        client = _get_client()
    except EnvironmentError as exc:
        return {
            "error":       str(exc),
            "total_score": 0,
            "max_score":   sum(c.get("marks", 0) for c in rubric if isinstance(c, dict)),
            "feedback":    "Grading is unavailable — API key not configured.",
            "breakdown":   [],
        }

    # Build a readable rubric block so the model knows exact criterion names + scales
    rubric_lines = []
    for i, crit in enumerate(rubric, 1):
        if isinstance(crit, dict):
            rubric_lines.append(
                f"{i}. Criterion: \"{crit.get('criterion', 'Untitled')}\"\n"
                f"   Maximum marks: {crit.get('marks', 0)}\n"
                f"   Description: {crit.get('description', 'No description provided')}"
            )
    rubric_text = "\n\n".join(rubric_lines)

    prompt = f"""You are a strict, objective grading assistant.

RUBRIC (grade EVERY criterion listed here):
{rubric_text}

STUDENT SUBMISSION:
{text}

GRADING RULES:
- You MUST include every criterion from the rubric in the breakdown array.
- awarded_marks MUST be a NUMBER (e.g. 7), never null, never a string.
- If the student earns zero, write 0.
- justification: 1-2 sentences explaining why that exact score was awarded.
- total_score MUST equal the exact sum of all awarded_marks values.
- Return ONLY valid JSON. No markdown, no text outside the JSON object.

REQUIRED JSON FORMAT — copy this structure exactly:
{{
    "total_score": <number — sum of all awarded_marks>,
    "max_score": <number — sum of all max marks from rubric>,
    "feedback": "<2-3 sentence overall feedback>",
    "breakdown": [
        {{
            "criterion": "<exact criterion name from rubric>",
            "max_marks": <number>,
            "awarded_marks": <number>,
            "justification": "<why this score was awarded>"
        }}
    ]
}}"""

    try:
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
    except Exception as exc:
        return {
            "error":       f"Groq API error: {exc}",
            "total_score": 0,
            "max_score":   sum(c.get("marks", 0) for c in rubric if isinstance(c, dict)),
            "feedback":    "Grading failed due to an API error. Please try again.",
            "breakdown":   [],
        }

    content = response.choices[0].message.content.strip()

    # Strip accidental markdown fences
    if "```" in content:
        lines = content.splitlines()
        content = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        ).strip()

    try:
        result = json.loads(content)

        # Safety pass: coerce awarded_marks to float, default 0
        for entry in result.get("breakdown", []):
            if not isinstance(entry.get("awarded_marks"), (int, float)):
                try:
                    entry["awarded_marks"] = float(entry["awarded_marks"])
                except (TypeError, ValueError):
                    entry["awarded_marks"] = 0.0

        return result

    except json.JSONDecodeError:
        return {
            "error":        "Model returned invalid JSON — please resubmit.",
            "raw_response": content,
            "total_score":  0,
            "max_score":    sum(c.get("marks", 0) for c in rubric if isinstance(c, dict)),
            "feedback":     "Grading failed. Please contact your tutor.",
            "breakdown":    [],
        }
