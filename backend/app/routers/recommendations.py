from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user
from ..errors import ForbiddenError
from ..models import User
from ..schemas import BookPublic, RecommendationItem, RecommendationReasons, RecommendationsResponse
from ..services.recommender import recommend_books

router = APIRouter(tags=["recommendations"])


@router.get("/users/{user_id}/recommendations", response_model=RecommendationsResponse)
async def get_recommendations(
    user_id: int,
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RecommendationsResponse:
    # Recommendations are built from a user's review/reservation history, so this is
    # treated as private the same way an inbox would be: only the token's own user.
    if current_user.id != user_id:
        raise ForbiddenError("You can only view your own recommendations")

    results = await recommend_books(session, user_id=user_id, limit=limit)
    return RecommendationsResponse(
        items=[
            RecommendationItem(
                book=BookPublic.model_validate(item.book),
                score=item.score,
                reasons=RecommendationReasons(
                    affinity=item.reasons.affinity,
                    quality_prior=item.reasons.quality_prior,
                    genre_prior=item.reasons.genre_prior,
                    exploration=item.reasons.exploration,
                    stockout_penalty=item.reasons.stockout_penalty,
                ),
            )
            for item in results
        ]
    )
