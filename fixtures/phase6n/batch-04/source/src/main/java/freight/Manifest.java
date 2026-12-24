package freight;

public record Manifest(Recipient recipient, CrateId[] crates) {}
