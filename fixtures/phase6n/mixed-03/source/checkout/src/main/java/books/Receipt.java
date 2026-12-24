package books;

public record Receipt(String orderId, Basket basket, long total) {}
