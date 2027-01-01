"""Data-only pending prompt changes. Diff documents are never stored."""

from dataclasses import asdict

from .diff_review import ParagraphChange, paragraph_changes, reviewed_text


def proposal_parts(before, after):
    return [asdict(part) for part in paragraph_changes(before, after)]


def unpack_parts(records):
    return [ParagraphChange(**record) for record in records]


def pending_review(review, editor, parts):
    before = reviewed_text(parts, staged=True)
    after = ''.join(part.old if part.decision == 'rejected' else part.new for part in parts)
    return review.begin(editor, before, after, changes=parts, staged=True)
