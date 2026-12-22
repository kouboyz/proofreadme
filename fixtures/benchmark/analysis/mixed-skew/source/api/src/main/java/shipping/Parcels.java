package shipping;

import jakarta.ws.rs.*;
import java.util.List;
import model.Parcel;

@Path("/parcels")
public interface Parcels {
    @GET List<Parcel> list();
    @GET @Path("/{id}") Parcel lookup(@PathParam("id") long id);
    @POST Parcel register(Parcel parcel);
    @GET @Path("/{id}/events") List<String> events(@PathParam("id") long id);
    @GET @Path("/{id}/label") String label(@PathParam("id") long id);
    @GET @Path("/{id}/receipt") String receipt(@PathParam("id") long id);
    @GET @Path("/{id}/weight") int weight(@PathParam("id") long id);
    @POST @Path("/{id}/label") void printLabel(@PathParam("id") long id);
    @PUT @Path("/{id}/weight") void setWeight(@PathParam("id") long id, int grams);
}
