package storm;

import jakarta.ws.rs.*;

@Path("/reports")
public interface Reports {
    @POST void report();
}
