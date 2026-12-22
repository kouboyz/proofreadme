package demo.web;

import demo.core.Account;
import org.apache.kafka.clients.producer.ProducerRecord;

public class AccountFixture {
    ProducerRecord<String, Account> message(Account value) {
        return new ProducerRecord<>("test", value);
    }
}
