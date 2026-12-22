package routes;

public interface MapMatcher {
    RoadSegment match(Coordinate point, Heading heading);
}
