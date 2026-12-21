"""Seed lookup tables and insert the example comment.

Run from the project root:  python -m app.db.seed
"""
from sqlalchemy import select

from app.db.models import Aspect, Product, ReviewReason
from app.db.session import SessionLocal
from app.services.ingest import ingest_prediction

ASPECTS = [
    "price", "availability", "quality", "service", "waiting time", "delivery",
    "cleanliness", "station facilities", "packaging", "security",
]
REVIEW_REASONS = ["low_confidence", "confident_neutral", "searched_not_found"]
# (name, family). Replace/extend with the full Naftal catalog; normalize spelling variants upstream.
PRODUCTS = [
    ("B13", "butane cylinders"), ("B6", "butane cylinders"), ("B3", "butane cylinders"),
    ("Naftilia", "lubricants"), ("Chelia", "lubricants"), ("Tassilia", "lubricants"),
    ("Tamillia", "lubricants"),
]

EXAMPLE = {
    "comment": "prix ghali bzaf mais service mli7",
    "sentiment": "mixed",
    "model_sentiment": "pos",
    "confidence": 0.612,
    "segments": [
        {"aspect": "price", "text": "prix ghali bzaf", "sentiment": "neg", "confidence": 0.548},
        {"aspect": "service", "text": "service mli7", "sentiment": "pos", "confidence": 0.665},
    ],
    "products": [],
    "needs_review": True,
    "review_reasons": ["low_confidence"],
}


def seed(session):
    for name in ASPECTS:
        if not session.scalar(select(Aspect).where(Aspect.name == name)):
            session.add(Aspect(name=name))
    for name in REVIEW_REASONS:
        if not session.scalar(select(ReviewReason).where(ReviewReason.name == name)):
            session.add(ReviewReason(name=name))
    for name, family in PRODUCTS:
        if not session.scalar(select(Product).where(Product.name == name)):
            session.add(Product(name=name, family=family))


if __name__ == "__main__":
    with SessionLocal() as session, session.begin():
        seed(session)
        comment, created = ingest_prediction(session, EXAMPLE)
        print(("inserted" if created else "already there:"), "comment id", comment.id)