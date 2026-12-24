package climate;

public record TemperatureSeries(
    StationPoint point,
    ObservationPeriod period,
    TemperatureReading[] readings
) {}
