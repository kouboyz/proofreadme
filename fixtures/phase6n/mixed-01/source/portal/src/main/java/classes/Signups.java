package classes;

import jakarta.ws.rs.*;

@Path("/classes/{classId}")
public interface Signups {
    @POST @Path("/students") void join();
    @GET @Path("/students") Roster roll();
    @GET @Path("/students/{id}") String info();
    @DELETE @Path("/students/{id}") void drop();
    @PUT @Path("/preferences") void preferences();
}
