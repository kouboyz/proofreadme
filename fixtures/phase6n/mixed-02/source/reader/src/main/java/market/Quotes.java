package market;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/prices")
public interface Quotes {
    @GetMapping("/{sku}") Price quote();
    @GetMapping("/{sku}/currency") String currency();
    @GetMapping("/{sku}/history") Price[] history();
    @GetMapping("/{sku}/limits") String limits();
}
