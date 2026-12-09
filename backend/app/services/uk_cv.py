from __future__ import annotations

from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from app.api.schemas import UKCVDraftExportRequest


def build_uk_cv_docx(draft: UKCVDraftExportRequest) -> bytes:
    """Build a simple UK-style CV document from user-reviewed draft content."""
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.6)
    section.bottom_margin = Inches(0.6)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(45, 55, 49)

    name = document.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name_run = name.add_run(draft.full_name.strip())
    name_run.bold = True
    name_run.font.size = Pt(20)

    target = document.add_paragraph()
    target.alignment = WD_ALIGN_PARAGRAPH.CENTER
    target_run = target.add_run(draft.target_job_title.strip())
    target_run.bold = True
    target_run.font.size = Pt(12)
    target_run.font.color.rgb = RGBColor(65, 103, 76)

    contact_details = [
        value.strip()
        for value in (draft.email, draft.phone, draft.location)
        if value and value.strip()
    ]
    if contact_details:
        contact = document.add_paragraph(" | ".join(contact_details))
        contact.alignment = WD_ALIGN_PARAGRAPH.CENTER

    if draft.professional_profile.strip():
        document.add_heading("Professional Profile", level=1)
        document.add_paragraph(draft.professional_profile.strip())

    if draft.skills:
        document.add_heading("Key Skills", level=1)
        document.add_paragraph(" · ".join(skill.strip() for skill in draft.skills))

    if draft.experience:
        document.add_heading("Employment History", level=1)
        for role in draft.experience:
            heading = document.add_paragraph()
            title = heading.add_run(role.title.strip())
            title.bold = True
            details = [
                value.strip()
                for value in (role.employer, role.start_date, role.end_date)
                if value and value.strip()
            ]
            if details:
                heading.add_run(f" | {' | '.join(details)}")
            for accomplishment in role.accomplishments:
                document.add_paragraph(
                    accomplishment.strip(),
                    style="List Bullet",
                )

    if draft.education:
        document.add_heading("Education and Qualifications", level=1)
        for qualification in draft.education:
            paragraph = document.add_paragraph()
            title = paragraph.add_run(qualification.qualification.strip())
            title.bold = True
            details = [
                value.strip()
                for value in (
                    qualification.institution,
                    qualification.start_date,
                    qualification.end_date,
                )
                if value and value.strip()
            ]
            if details:
                paragraph.add_run(f" | {' | '.join(details)}")

    output = BytesIO()
    document.save(output)
    return output.getvalue()
