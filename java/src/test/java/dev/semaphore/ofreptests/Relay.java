package dev.semaphore.ofreptests;

/** The relay under test, which the caller runs (RELAY_URL). */
final class Relay implements AutoCloseable {
    final String url;

    private Relay(String url) {
        this.url = url;
    }

    static Relay connect() {
        return new Relay(Scenarios.required("RELAY_URL").replaceAll("/+$", ""));
    }

    @Override
    public void close() {
        // the caller stops the relay
    }
}
