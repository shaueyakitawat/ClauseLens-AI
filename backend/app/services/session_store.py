"""Abstract session storage and lightweight in-memory implementation."""

from abc import ABC, abstractmethod
from threading import RLock
from typing import Dict, Optional

from app.models.contract import ContractDocument
from app.models.review import ReviewResult


class SessionStore(ABC):
    """Storage abstraction so in-memory state can be swapped later."""

    @abstractmethod
    def save_document(self, document: ContractDocument) -> None:
        """Persist a contract document."""

    @abstractmethod
    def get_document(self, document_id: str) -> Optional[ContractDocument]:
        """Retrieve a contract document by ID."""

    @abstractmethod
    def save_review(self, review: ReviewResult) -> None:
        """Persist a review result."""

    @abstractmethod
    def get_review(self, review_id: str) -> Optional[ReviewResult]:
        """Retrieve a review result by ID."""

    @abstractmethod
    def delete_review(self, review_id: str) -> bool:
        """Remove a review result by ID."""


class InMemorySessionStore(SessionStore):
    """Thread-safe in-memory session store for the evaluation prototype."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._documents: Dict[str, ContractDocument] = {}
        self._reviews: Dict[str, ReviewResult] = {}

    def save_document(self, document: ContractDocument) -> None:
        with self._lock:
            self._documents[document.id] = document

    def get_document(self, document_id: str) -> Optional[ContractDocument]:
        with self._lock:
            return self._documents.get(document_id)

    def save_review(self, review: ReviewResult) -> None:
        with self._lock:
            self._reviews[review.review_id] = review

    def get_review(self, review_id: str) -> Optional[ReviewResult]:
        with self._lock:
            return self._reviews.get(review_id)

    def delete_review(self, review_id: str) -> bool:
        with self._lock:
            return self._reviews.pop(review_id, None) is not None
