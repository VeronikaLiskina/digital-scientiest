from typing import TYPE_CHECKING

from sqlalchemy import Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base
from app.models.associations import author_laboratories

if TYPE_CHECKING:
    from app.models.author import Author


class Laboratory(Base):
    __tablename__ = "laboratories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    __table_args__ = (Index("uq_laboratories_name_lower", func.lower(name), unique=True),)
    authors: Mapped[list["Author"]] = relationship(
        secondary=author_laboratories,
        back_populates="laboratories",
        lazy="selectin",
        order_by="Author.full_name",
        passive_deletes=True,
    )
