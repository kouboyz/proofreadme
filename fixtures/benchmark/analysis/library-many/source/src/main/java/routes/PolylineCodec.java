package routes;

public interface PolylineCodec {
    String encode(Polyline line);
    Polyline decode(String geometry);
}
