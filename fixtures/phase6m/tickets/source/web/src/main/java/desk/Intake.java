package desk;

import jakarta.ws.rs.*;

@Path("/tickets")
public interface Intake {
    @POST void report();
    @GET @Path("/{ref}") String inspect();
    @GET @Path("/{ref}/assignee") String assignee();
    @PATCH @Path("/{ref}/severity") void escalate();
}
