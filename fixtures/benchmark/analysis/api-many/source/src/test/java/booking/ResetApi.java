package booking;

import jakarta.ws.rs.DELETE;
import jakarta.ws.rs.Path;

@Path("/all")
public interface ResetApi {
    @DELETE void reset();
}
