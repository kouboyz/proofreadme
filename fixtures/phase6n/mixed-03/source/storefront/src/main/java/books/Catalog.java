package books;

import jakarta.ws.rs.*;

@Path("/")
public interface Catalog {
    @GET @Path("/books") String catalog();
    @GET @Path("/books/{isbn}") String book();
    @GET @Path("/books/{isbn}/authors") String author();
    @POST @Path("/orders") Receipt buy(Basket basket);
    @GET @Path("/orders/{id}") String follow();
}
