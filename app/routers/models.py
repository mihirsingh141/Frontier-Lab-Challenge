from fastapi import APIRouter, Depends

from app.dependencies import get_review_services
from app.model_choice import PROVIDER_LABELS, ReviewServices, UnknownModel
from app.models.review import ModelGroup, ModelsResponse

router = APIRouter(prefix="/models", tags=["models"])


@router.get("", response_model=ModelsResponse)
def list_models(services: ReviewServices = Depends(get_review_services)) -> ModelsResponse:
    """The models a message can use, grouped by provider. Only providers with an API key."""
    groups = [
        ModelGroup(provider=provider, label=PROVIDER_LABELS.get(provider, provider), models=models)
        for provider, models in services.available().items()
    ]
    try:
        default = services.default()
    except UnknownModel:
        default = None
    return ModelsResponse(default=default, groups=groups)
