package batch;

import common.Entry;
import java.io.PrintWriter;

public class EntryWriter {
    public void export(Iterable<Entry> entries, PrintWriter csv) {
        for (Entry entry : entries) {
            csv.println(entry.id() + "," + entry.cents());
        }
    }
}
