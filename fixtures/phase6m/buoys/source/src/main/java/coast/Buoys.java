package coast;

import jakarta.ws.rs.*;

@Path("/buoys")
public interface Buoys {
    @GET String browse();
    @GET @Path("/{code}") String view();
    @GET @Path("/{code}/depth") String depth();
    @GET @Path("/{code}/hull") String hull();
    @GET @Path("/{code}/status") String status();
    @POST void install();
    @PUT @Path("/{code}/position") void relocate();
    @POST @Path("/{code}/calibrate") void calibrate();
}
