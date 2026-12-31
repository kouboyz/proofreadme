package demo;

public class ImportMain {
    public static void main(String[] args) {
        String value = CsvReader.read();
        Converter.convert(value);
    }

    static void unused() {
        System.out.println("not called");
    }
}
