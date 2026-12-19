from typing import Any, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Select, Subquery, func, or_, select, true
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.schemas.catalogue import PageQuery

Eligible = Select[tuple[UUID, Any]]


def search(
    term: str, *columns: InstrumentedAttribute[str | None] | InstrumentedAttribute[str]
) -> ColumnElement[bool]:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return or_(*(column.ilike(f"%{escaped}%", escape="\\") for column in columns))


def fetch_page[Model](
    db: Session,
    model: type[Model],
    identifier: InstrumentedAttribute[UUID],
    eligible: Eligible,
    query: PageQuery,
) -> tuple[list[Model], int]:
    page, total = page_relation(eligible, query)
    rows = db.execute(
        select(model, total.c.total)
        .select_from(total.outerjoin(page, true()).outerjoin(model, identifier == page.c.id))
        .order_by(page_sort(page, query), page.c.id)
    ).all()
    return [row[0] for row in rows if row[0] is not None], cast(int, rows[0][1])


def page_relation(eligible: Select[Any], query: PageQuery) -> tuple[Subquery, Subquery]:
    matches = eligible.cte("eligible")
    total = select(func.count().label("total")).select_from(matches).subquery()
    sort = matches.c.sort_key.desc() if query.order == "desc" else matches.c.sort_key.asc()
    page = (
        select(matches)
        .order_by(sort, matches.c.id)
        .limit(query.limit)
        .offset(query.offset)
        .subquery()
    )
    return page, total


def page_sort(page: Subquery, query: PageQuery) -> ColumnElement[Any]:
    return page.c.sort_key.desc() if query.order == "desc" else page.c.sort_key.asc()
