from datetime import datetime

from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from . import services
from .clients import geocoding
from .clients.http import UpstreamError
from .serializers import HeatmapSerializer, PlanSerializer


def exception_handler(error, context):
    """Every error reaches the client as {"detail": "..."}."""
    if isinstance(error, services.InvalidTrip):
        return Response({"detail": str(error)}, status=400)
    if isinstance(error, UpstreamError):
        return Response({"detail": str(error)}, status=502)
    response = drf_exception_handler(error, context)
    if response is not None and isinstance(error, ValidationError):
        response.data = {"detail": "Some trip details are not valid.", "fields": response.data}
    return response


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def places(request):
    query = request.query_params.get("q", "").strip()[:120]
    return Response({"places": geocoding.search(query) if len(query) >= 3 else []})


@api_view(["POST"])
def plan(request):
    serializer = PlanSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        departure = datetime.fromisoformat(data.pop("departure"))
    except ValueError:
        raise services.InvalidTrip("The departure date is not valid.") from None
    return Response(services.plan_trip(services.TripRequest(departure=departure, **data)))


@api_view(["POST"])
def heatmap(request):
    serializer = HeatmapSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(services.build_heatmap(**serializer.validated_data))
