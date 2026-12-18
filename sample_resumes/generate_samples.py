"""Generate three synthetic PDF resumes for testing and demo purposes (Section 16.4)."""

from pathlib import Path
import pymupdf as fitz

SAMPLE_DIR = Path(__file__).resolve().parent

RESUMES = {
    "fresher_python_developer.pdf": """AARAV MEHTA
Fresher Python & Backend Developer

SUMMARY
MCA final-year student with hands-on experience building REST APIs with Python, FastAPI,
and SQLite/PostgreSQL. Strong foundation in data structures, SQL queries, and automated testing.

EDUCATION
Master of Computer Applications (MCA) - National Institute of Technology (2024 - 2026)
B.Sc. Computer Science - University of Pune (2021 - 2024)

SKILLS
Python, FastAPI, SQL, SQLite, PostgreSQL, Git, Pytest, REST APIs, Docker basics

PROJECTS
1. TaskFlow API (Python, FastAPI, SQLite, Pytest)
   - Built a task management REST API with role-based endpoints and pagination.
   - Wrote 25 unit and integration tests using pytest and httpx.
2. Library Ledger System (Python, PostgreSQL)
   - Designed normalized relational tables for books, members, and loan history.
   - Improved overdue query speed by adding composite indexes.

CERTIFICATIONS
Python Programming Specialization (2025)
""",
    "fullstack_frontend_developer.pdf": """DIYA KAPOOR
Frontend & Full-Stack Developer (1.5 Years Experience)

SUMMARY
Full-stack developer focused on accessible React and TypeScript interfaces backed by
Node.js and Python microservices.

EXPERIENCE
Junior Software Engineer - BrightWave Digital (2025 - Present)
- Built reusable React + TypeScript dashboard components and form validation hooks.
- Collaborated with backend engineers to integrate REST endpoints and reduce load time by 28%.

SKILLS
JavaScript, TypeScript, React, HTML5, CSS3, Node.js, Python, Git, Jest

PROJECTS
1. Accessibility Audit Helper (TypeScript, React, CSS)
   - Created a keyboard-navigable contrast and ARIA checklist tool for web teams.
2. Portfolio Analytics Tracker (React, Node.js, SQLite)
   - Implemented client-side charts and responsive mobile layouts.

EDUCATION
B.Tech in Information Technology (2021 - 2025)
""",
    "marketing_analyst_non_software.pdf": """ROHAN VERMA
Digital Marketing & Growth Analyst

SUMMARY
Analytical marketing graduate experienced in campaign attribution, A/B testing,
customer segmentation, and spreadsheet reporting for e-commerce brands.

EXPERIENCE
Marketing Intern - ShopNest Retail (6 months)
- Managed weekly email and social media campaigns across 4 product categories.
- Analysed conversion funnel drop-offs in Excel and Google Analytics, lifting CTR by 14%.

SKILLS
Campaign Strategy, A/B Testing, Google Analytics, Excel, SQL basics, Content Copywriting,
Market Research, Stakeholder Presentations

PROJECTS
1. D2C Retention Cohort Study
   - Segmented 12,000 customer orders to identify 30-day repeat purchase drivers.
2. Seasonal Product Launch Plan
   - Created messaging matrix, budget allocation, and KPI tracking sheet.

EDUCATION
MBA Marketing & Analytics (2024 - 2026)
""",
}


def generate_all() -> None:
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    for filename, content in RESUMES.items():
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 60), content.strip(), fontsize=11)
        doc.save(SAMPLE_DIR / filename)
        doc.close()


if __name__ == "__main__":
    generate_all()
    print("Generated 3 synthetic sample resumes in", SAMPLE_DIR)
