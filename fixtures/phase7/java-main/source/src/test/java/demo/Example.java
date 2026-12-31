package demo;

import java.nio.file.Files;
import java.nio.file.Path;

public class Example {
    public static void main(String[] args) throws Exception {
        String names = Files.readString(Path.of("fixture.txt"));
        String result = normalize(names);
        Files.writeString(Path.of("test-only.txt"), result);
    }

    private static String normalize(String names) {
        return names.toLowerCase();
    }
}
