import jakarta.ws.rs.GET;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.PathParam;
import java.util.List;

@Path("/entries")
public class Entries {
    @GET
    public List<String> list() { return List.of("entry-1"); }

    @GET @Path("/{id}")
    public String get(@PathParam("id") String id) { return id; }
}
