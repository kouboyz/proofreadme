package stub;

import org.springframework.web.bind.annotation.PostMapping;

public interface PaymentApi {
    @PostMapping("/payments") String charge(String request);
}
