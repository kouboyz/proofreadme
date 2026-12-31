package demo;

import org.junit.jupiter.api.Test;

class ImportTest {
    @Test
    void trimsInput() {
        org.junit.jupiter.api.Assertions.assertEquals("x", Converter.convert(" x "));
    }
}
