package demo;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
// MARKER_010

/**
 * Sample fixture for the Gate 0 long-screenshot spike.
 * It exists only to give the Monaco editor enough vertical content.
 */
public class Sample {

    private final Map<String, Integer> counters = new HashMap<>();
    private final List<String> events = new ArrayList<>();
// MARKER_020
    private String title;
    private int threshold;
    private int version;

    public Sample() {
        this("sample", 42);
    }

    public Sample(String title, int threshold) {
// MARKER_030
        this.title = Objects.requireNonNull(title, "title");
        this.threshold = threshold;
        this.version = 1;
    }

    public String getTitle() {
        return title;
    }

// MARKER_040
    public int getThreshold() {
        return threshold;
    }

    public void setThreshold(int threshold) {
        this.threshold = threshold;
        this.version++;
    }

// MARKER_050
    public void add(String key) {
        counters.merge(key, 1, Integer::sum);
        events.add("add:" + key);
        if (events.size() > 1000) {
            events.remove(0);
        }
    }

    public void addAll(List<String> keys) {
// MARKER_060
        for (String key : keys) {
            add(key);
        }
    }

    public int count(String key) {
        return counters.getOrDefault(key, 0);
    }

// MARKER_070
    public boolean isAboveThreshold(int value) {
        return value > threshold;
    }

    public Optional<String> lastEvent() {
        if (events.isEmpty()) {
            return Optional.empty();
        }
        return Optional.of(events.get(events.size() - 1));
// MARKER_080
    }

    public List<String> snapshot() {
        return new ArrayList<>(events);
    }

    public Map<String, Integer> summary() {
        Map<String, Integer> result = new LinkedHashMap<>();
        counters.entrySet().stream()
// MARKER_090
                .sorted((a, b) -> Integer.compare(b.getValue(), a.getValue()))
                .forEach(e -> result.put(e.getKey(), e.getValue()));
        return result;
    }

    public List<String> filterEvents(String prefix) {
        List<String> matched = new ArrayList<>();
        for (String event : events) {
            if (event.startsWith(prefix)) {
// MARKER_100
                matched.add(event);
            }
        }
        return matched;
    }

    public void clear() {
        counters.clear();
        events.clear();
// MARKER_110
        version++;
    }

    public int getVersion() {
        return version;
    }

    @Override
    public String toString() {
// MARKER_120
        return "Sample{title='" + title + "', threshold=" + threshold
                + ", counters=" + counters + ", version=" + version + "}";
    }

    @Override
    public boolean equals(Object other) {
        if (this == other) {
            return true;
        }
// MARKER_130
        if (!(other instanceof Sample)) {
            return false;
        }
        Sample that = (Sample) other;
        return threshold == that.threshold
                && version == that.version
                && Objects.equals(title, that.title);
    }

// MARKER_140
    @Override
    public int hashCode() {
        return Objects.hash(title, threshold, version);
    }

    public static Sample empty() {
        return new Sample("empty", 0);
    }

// MARKER_150
    public static Sample of(String title, int threshold) {
        Sample sample = new Sample(title, threshold);
        sample.add("init");
        return sample;
    }

    public static int sumCounters(Sample sample) {
        int total = 0;
        for (int value : sample.counters.values()) {
// MARKER_160
            total += value;
        }
        return total;
    }

    public static Optional<Sample> pickLarger(Sample a, Sample b) {
        int left = sumCounters(a);
        int right = sumCounters(b);
        if (left == right) {
// MARKER_170
            return Optional.empty();
        }
        return left > right ? Optional.of(a) : Optional.of(b);
    }

    public static void main(String[] args) {
        System.out.println(Sample.of("demo", 10).count("init"));
    }
}
// MARKER_180
