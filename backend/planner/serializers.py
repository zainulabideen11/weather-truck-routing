from rest_framework import serializers


class PointField(serializers.ListField):
    """[lat, lon]"""

    child = serializers.FloatField(min_value=-180, max_value=180)

    def __init__(self, **kwargs):
        super().__init__(min_length=2, max_length=2, **kwargs)

    def to_internal_value(self, data):
        lat, lon = super().to_internal_value(data)
        if not -85 <= lat <= 85:
            raise serializers.ValidationError("Latitude is out of range.")
        return (lat, lon)


class LoadField(serializers.FloatField):
    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_value=100_000, **kwargs)


class PlanSerializer(serializers.Serializer):
    origin = PointField()
    destination = PointField()
    # Wall-clock time at the origin. Kept as text so no server zone is applied.
    departure = serializers.RegexField(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    load_lb = LoadField()
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50])


class HeatmapSerializer(serializers.Serializer):
    corridor = serializers.ListField(child=PointField(), min_length=1, max_length=2000)
    start = serializers.DateTimeField()
    load_lb = LoadField()
