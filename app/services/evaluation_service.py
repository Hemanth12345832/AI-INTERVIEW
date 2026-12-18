from app.schemas.report import AnswerEvaluationLLM

WEIGHTS: dict[str, float] = {
    "role_knowledge": 0.30,
    "problem_solving": 0.25,
    "communication": 0.20,
    "resume_understanding": 0.15,
    "relevance": 0.10,
}


def validate_category_scores(category_scores: dict[str, float | int]) -> None:
    """Ensure all 5 rubric dimensions are present and within [0, 5]."""
    for key in WEIGHTS:
        if key not in category_scores:
            raise ValueError(f"Missing rubric dimension: {key}")
        val = category_scores[key]
        if not (0 <= val <= 5):
            raise ValueError(f"Score for {key} must be between 0 and 5, got {val}")


def calculate_score(category_scores: dict[str, float | int]) -> float:
    """Deterministically calculate the 0-100 weighted overall score in Python."""
    validate_category_scores(category_scores)
    weighted = sum(
        (float(category_scores[key]) / 5.0) * weight * 100.0
        for key, weight in WEIGHTS.items()
    )
    return round(weighted, 1)


def get_score_label(overall_score: float) -> str:
    if overall_score >= 85:
        return "Excellent"
    if overall_score >= 70:
        return "Good"
    if overall_score >= 50:
        return "Fair"
    return "Needs Improvement"


def extract_dimension_scores(evaluation: AnswerEvaluationLLM) -> dict[str, int]:
    return {
        "role_knowledge": evaluation.role_knowledge.score,
        "problem_solving": evaluation.problem_solving.score,
        "communication": evaluation.communication.score,
        "resume_understanding": evaluation.resume_understanding.score,
        "relevance": evaluation.relevance.score,
    }
