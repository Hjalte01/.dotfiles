{
  description = "My reproducible NixOS system";

  inputs = {
    # The main NixOS repository
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable"; # or "nixos-23.11" for stable

    # Home Manager, for handling dotfiles
    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Match the PC's API-only OpenCode without changing the LPS system pin.
    nixpkgs-opencode.url = "github:nixos/nixpkgs/c56a87d8e41ce69bd2af57eb35dcc117a9dfca33";

    # Keep media security updates independent of the host and kernel pins.
    nixpkgs-um870-media.url = "github:NixOS/nixpkgs/nixos-26.05";

    nixpkgs-um870-kernel.url = "github:NixOS/nixpkgs/c555305170f8bdcc9d420912c04cdf3d6d61d08c";

    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    debugger-system.url = "github:Hjalte01/debugger_system";

    breakd.url = "github:simonwinther/breakd";

    handy = {
      url = "github:cjpais/Handy/v0.9.8";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = {
    self,
    nixpkgs,
    home-manager,
    disko,
    breakd,
    handy,
    ...
  } @ inputs: let
    # System configuration shared by the main PC and mobile VPS.
    commonNixosModule = {...}: {
      virtualisation.docker.enable = true;
      users.users.hjalte.extraGroups = ["docker"];

      # Clean on alternate dates, keeping two days and at least three generations.
      programs.nh = {
        enable = true;
        clean = {
          enable = true;
          dates = "*-*-1/1 03:00:00";
          extraArgs = "--keep-since 2d --keep 3";
        };
      };
    };
  in {
    nixosConfigurations = {
      nixos = nixpkgs.lib.nixosSystem {
        system = "x86_64-linux";
        modules = [
          commonNixosModule
          ./nixos/hardware-configuration.nix
          ./nixos/configuration.nix
          breakd.nixosModules.default
          inputs.debugger-system.nixosModules.default
          { services.input-debugger.enable = true; }

          # Setup Home Manager as a module
          home-manager.nixosModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.sharedModules = [handy.homeManagerModules.default];
            # REPLACE "yourusername" with your actual linux username!
            home-manager.users.hjalte = import ./home-manager/home.nix;
          }
        ];
      };

      um870 = nixpkgs.lib.nixosSystem {
        system = "x86_64-linux";
        specialArgs = {
          isVpsGuest = false;
          openCodeApi = inputs.nixpkgs-opencode.legacyPackages.x86_64-linux.callPackage ./pkgs/opencode-api.nix {};
          um870MediaPkgs = import inputs.nixpkgs-um870-media { system = "x86_64-linux"; };
          um870KernelPkgs = import inputs.nixpkgs-um870-kernel { system = "x86_64-linux"; };
          handyPackage = handy.packages.x86_64-linux.default;
        };
        modules = [
          commonNixosModule
          disko.nixosModules.disko
          ./nixos/mobile-dev.nix
          ./nixos/um870.nix
          { system.configurationRevision = self.rev or "dirty"; }
          home-manager.nixosModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.users.hjalte = import ./home-manager/mobile-dev.nix;
          }
        ];
      };

      mobile-dev = nixpkgs.lib.nixosSystem {
        system = "x86_64-linux";
        modules = [
          commonNixosModule
          disko.nixosModules.disko
          ./nixos/mobile-dev.nix
          {system.configurationRevision = self.rev or "dirty";}

          home-manager.nixosModules.home-manager
          {
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.users.hjalte = import ./home-manager/mobile-dev.nix;
          }
        ];
      };
    };
  };
}
