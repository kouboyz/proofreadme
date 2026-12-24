package storm;

import jakarta.ws.rs.*;

@Path("/shelters")
public interface Shelters {
    @GET @Path("/nearest") String nearest();
}
