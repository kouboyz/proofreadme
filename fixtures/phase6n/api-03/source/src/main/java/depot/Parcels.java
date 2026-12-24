package depot;

import jakarta.ws.rs.*;

@Path("/parcels")
public interface Parcels {
    @GET String browse();
    @GET @Path("/{ref}") String track();
    @GET @Path("/{ref}/events") String events();
    @GET @Path("/{ref}/weight") int weight();
    @GET @Path("/{ref}/label") String label();
    @GET @Path("/{ref}/proof") String proof();
    @POST @Path("/{ref}/redirect") void redirect();
    @DELETE @Path("/{ref}/pickup") void cancelPickup();
}
