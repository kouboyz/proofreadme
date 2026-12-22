package routes;

public interface PlaceSearch {
    java.util.List<Place> search(String query, BoundingBox area);
}
