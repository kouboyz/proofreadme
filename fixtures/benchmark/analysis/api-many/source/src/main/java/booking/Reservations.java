package booking;

import jakarta.ws.rs.*;
import java.util.List;

@Path("/reservations")
public interface Reservations {
    @POST String create(String reservation);
    @GET List<String> list();
    @GET @Path("/{id}") String find(@PathParam("id") long id);
    @PUT @Path("/{id}") void update(@PathParam("id") long id, String reservation);
    @PATCH @Path("/{id}/dates") void reschedule(@PathParam("id") long id, String dates);
    @POST @Path("/{id}/confirm") void confirm(@PathParam("id") long id);
    @DELETE @Path("/{id}") void cancel(@PathParam("id") long id);

    @GET @Path("/{id}/guests") List<String> guests(@PathParam("id") long id);
    @POST @Path("/{id}/guests") void addGuest(@PathParam("id") long id, String guest);
    @GET @Path("/{id}/guests/{guestId}")
    String guest(@PathParam("id") long id, @PathParam("guestId") long guestId);
    @PUT @Path("/{id}/guests/{guestId}")
    void editGuest(@PathParam("id") long id, @PathParam("guestId") long guestId, String guest);
    @DELETE @Path("/{id}/guests/{guestId}")
    void removeGuest(@PathParam("id") long id, @PathParam("guestId") long guestId);

    @GET @Path("/{id}/notes") List<String> notes(@PathParam("id") long id);
    @POST @Path("/{id}/notes") void addNote(@PathParam("id") long id, String note);
    @GET @Path("/{id}/notes/{noteId}")
    String note(@PathParam("id") long id, @PathParam("noteId") long noteId);
    @PUT @Path("/{id}/notes/{noteId}")
    void editNote(@PathParam("id") long id, @PathParam("noteId") long noteId, String note);
    @DELETE @Path("/{id}/notes/{noteId}")
    void removeNote(@PathParam("id") long id, @PathParam("noteId") long noteId);

    @GET @Path("/{id}/history") List<String> history(@PathParam("id") long id);
    @GET @Path("/{id}/receipt") String receipt(@PathParam("id") long id);
    @GET @Path("/{id}/status") String status(@PathParam("id") long id);
}
