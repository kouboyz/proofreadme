package routes;

public interface Geocoder {
    Coordinate locate(Address address);
}
