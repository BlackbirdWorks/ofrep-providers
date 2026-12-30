namespace InProcessTests;

/// <summary>The relay under test, which the caller runs (RELAY_URL).</summary>
public sealed class Relay : IDisposable
{
    private Relay(string url) => Url = url;

    public string Url { get; }

    public static Task<Relay> ConnectAsync() => Task.FromResult(new Relay(Env.Required("RELAY_URL").TrimEnd('/')));

    public void Dispose()
    {
        // the caller stops the relay
    }
}

/// <summary>The variables of the image contract.</summary>
public static class Env
{
    public static string Required(string name) =>
        Environment.GetEnvironmentVariable(name) is { Length: > 0 } value
            ? value
            : throw new InvalidOperationException($"{name} is not set");
}
