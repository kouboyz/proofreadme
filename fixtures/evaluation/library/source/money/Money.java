package money;

public record Money(long cents) {
    public Money {
        MoneyCheck.requireNonNegative(cents);
    }
}

final class MoneyCheck {
    static void requireNonNegative(long cents) {
        if (cents < 0) throw new IllegalArgumentException();
    }
}
