package demo;

import java.nio.file.Files;
import java.nio.file.Path;

public class Export {
    public static void main(String[] args) throws Exception {
        Path input = Path.of("data/names.txt");
        String names = Files.readString(input);
        String result = normalize(names);
        Files.writeString(Path.of("upper.txt"), result);
    }

    private static String normalize(String names) {
        return names.toUpperCase();
    }

    private static void unused(String names) throws Exception {
        Files.writeString(Path.of("unused.txt"), names);
    }
}
