package sample;

import org.springframework.batch.infrastructure.item.ItemProcessor;

public class Capitalize implements ItemProcessor<Name, Name> {
    @Override
    public Name process(final Name item) {
        final String firstName = item.firstName().toUpperCase();
        final String lastName = item.lastName().toUpperCase();
        final Name result = new Name(firstName, lastName);
        return result;
    }
}
