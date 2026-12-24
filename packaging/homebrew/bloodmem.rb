# Homebrew Formula template for VanTanev/homebrew-tap (Formula/bloodmem.rb).
# The release workflow populates __VERSION__ and __SHA256_*__ placeholders from
# SHA256SUMS.txt and attaches the ready-to-publish bloodmem.rb to each release.
# A Formula (rather than a Cask) avoids macOS download quarantine on CLI binaries.
# Install once published:
#   brew install VanTanev/tap/bloodmem
#   bmem init

class Bloodmem < Formula
  desc "Permanent, append-only memory CLI for AI agents"
  homepage "https://github.com/VanTanev/bloodmem"
  version "__VERSION__"
  license "MIT"

  on_macos do
    depends_on macos: :sequoia
    depends_on arch: :arm64

    url "https://github.com/VanTanev/bloodmem/releases/download/v#{version}/bloodmem-macos-arm64.tar.gz"
    sha256 "__SHA256_MACOS_ARM64__"
  end

  on_linux do
    on_intel do
      url "https://github.com/VanTanev/bloodmem/releases/download/v#{version}/bloodmem-linux-x86_64.tar.gz"
      sha256 "__SHA256_LINUX_X86_64__"
    end

    on_arm do
      url "https://github.com/VanTanev/bloodmem/releases/download/v#{version}/bloodmem-linux-arm64.tar.gz"
      sha256 "__SHA256_LINUX_ARM64__"
    end
  end

  def install
    bin.install "bmem"
    doc.install "third-party"
  end

  def caveats
    <<~EOS
      Run `bmem init` once to create ~/.bloodmem/memory (or reuse ~/.optmem/memory if present) and print the setup block for AGENTS.md.
      Optional hybrid search models live in ~/.bloodmem/models, ~/.optmem/models, or $BLOODMEM_MODELS.
    EOS
  end

  test do
    %w[LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt NOTICES.txt].each do |notice|
      assert_predicate doc/"third-party"/notice, :size?
    end
    ENV["MEMORY_DIR"] = (testpath/"memory").to_s
    assert_match "Created", shell_output("#{bin}/bmem init")
    assert_match "You are awake.", shell_output("#{bin}/bmem wake")
  end
end
