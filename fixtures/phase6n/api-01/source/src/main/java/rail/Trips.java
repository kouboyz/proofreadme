package rail;

import jakarta.ws.rs.*;

@Path("/trips")
public interface Trips {
    @GET String browse();
    @GET @Path("/search") String search();
    @GET @Path("/{trip}") String trip();
    @GET @Path("/{trip}/amenities") String amenities();
    @GET @Path("/{trip}/bicycles") String bicycles();
    @GET @Path("/{trip}/calls") String calls();
    @GET @Path("/{trip}/delay") int delay();
    @GET @Path("/{trip}/operator") String operator();
    @GET @Path("/{trip}/platform") String platform();
    @GET @Path("/{trip}/map") String routeMap();
    @GET @Path("/{trip}/vehicles") String vehicles();
}
