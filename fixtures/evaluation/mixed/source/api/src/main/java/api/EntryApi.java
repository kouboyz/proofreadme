package api;

import common.Entry;
import jakarta.ws.rs.GET;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.PathParam;

@Path("/entries")
public interface EntryApi {
    @GET
    @Path("/{id}")
    Entry lookup(@PathParam("id") long id);
}
