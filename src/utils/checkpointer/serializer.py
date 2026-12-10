from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from src.models import AnalystReport, Citation, Finding, InvestigationOutput, Rejection, Source


def build_serializer() -> JsonPlusSerializer:
    # Saved state is only loaded back into the classes listed here. LangGraph is moving
    # to block unlisted types, and a database should not decide which classes get built.
    allowed = [(c.__module__, c.__name__) for c in (AnalystReport, Citation, Finding, InvestigationOutput, Rejection, Source)]
    return JsonPlusSerializer(allowed_msgpack_modules=allowed)
